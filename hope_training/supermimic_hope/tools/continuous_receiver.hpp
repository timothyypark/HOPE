#pragma once
// Offline four-stroke receiver. The input is a fixed-HOME schema 4 mailbox,
// never a mobile schema 5 command. One receiver instance per flight.
#include <algorithm>
#include <array>
#include <cmath>
#include <cstdint>
#include <istream>
#include <stdexcept>

struct StreamContract {
  double home_y, plane, split, freeze, step_fh, step_bh, boundary, clear_packets;
  std::array<double, 4> lead, lock;
  std::array<double, 5> radius;
  std::array<double, 2> near_lock;
  std::array<double, 12> position, velocity;

  void read(std::istream& in) {
    in >> home_y >> plane >> split >> freeze >> step_fh >> step_bh >> boundary >> clear_packets;
    auto load = [&](auto& a) { for (double& x : a) in >> x; };
    load(lead); load(radius); load(lock); load(near_lock); load(position); load(velocity);
    if (!in) throw std::runtime_error("invalid four-stroke contract");
  }
};

struct ContinuousReceiver {
  uint64_t flight = 0, seen = 0, revision = 0;
  int side = 0, candidate = 0, confirmations = 0;
  double deadline = 0, home_x = 0;
  std::array<double, 6> target{};

  template<class Snapshot>
  void step(const Snapshot& s, double now, const StreamContract& c, bool shortening) {
    if (s.flight_revoked) throw std::runtime_error("revoked flight");
    if (s.has_valid && s.cmd.command_seq != seen) {
      const auto& m = s.cmd;
      if (m.schema != 4 || (flight && m.flight_id != flight))
        throw std::runtime_error("expected one fixed-HOME flight");
      seen = m.command_seq;
      flight = m.flight_id;
      const double y = m.pos_w[1] - c.home_y;
      const int hand = y <= c.split ? 1 : -1;
      const int base = hand < 0 ? 6 : 0;
      const double remaining = s.control_time_to_strike_s;
      bool accept = remaining > 0 && (!revision || deadline - now >= c.freeze - 5e-7)
                    && (!side || side == hand);
      for (int i = 0; i < 3; ++i) {
        const int j = base + 2*i;
        const double p = m.pos_w[i] - (i == 0 ? home_x : i == 1 ? c.home_y : 0.);
        accept &= p >= c.position[j] && p <= c.position[j+1]
                  && m.vel_w[i] >= c.velocity[j] - .30 && m.vel_w[i] <= c.velocity[j+1] + .30;
      }
      if (accept) {
        const double stamp = now + remaining;
        deadline = revision ? std::clamp(stamp, deadline - .060, deadline + (shortening ? .019 : .060)) : stamp;
        revision = m.revision_id;
        target = {c.plane, y, m.pos_w[2], m.vel_w[0], m.vel_w[1], m.vel_w[2]};
        const auto bin = std::lower_bound(c.lead.begin(), c.lead.end(), deadline-now) - c.lead.begin();
        confirmations = std::abs(y-c.split) > c.radius[bin] ? 1 + (candidate == hand ? confirmations : 0) : 0;
        candidate = hand;
      }
    }
    // Advance on every policy tick, even when no new command has arrived.
    if (revision && !side) {
      const double y = target[1];
      const int family = candidate > 0 ? (y < c.step_fh ? 2 : 0) : (y > c.step_bh ? 3 : 1);
      const bool near = family < 2 && std::abs(y-c.split) <= c.boundary;
      if (confirmations >= c.clear_packets || deadline-now <= (near ? c.near_lock[family] : c.lock[family]) + 5e-7)
        side = candidate;
    }
  }
};
