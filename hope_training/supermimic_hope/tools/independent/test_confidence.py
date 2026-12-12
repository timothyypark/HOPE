"""Run directly with the trainer Python interpreter, CPU only."""
import unittest

import numpy as np
from confidence import Confidence


class TestConfidence(unittest.TestCase):
    def test_outlier_confirmation_and_gap(self):
        filt = Confidence((3,))
        prev = np.zeros((3,7))
        dp = np.array([[0,.001,0],[0,.05,0],[0,.05,0]])
        dv = np.array([[0,0,.002],[0,0,.25],[0,0,.25]])
        def step(active):
            return filt.apply(prev,dp,dv,np.array(active),np.full(3,60.))
        p,v = step([True,True,True])
        np.testing.assert_allclose(p[0],dp[0])
        np.testing.assert_allclose(v[0],dv[0])
        self.assertLess(p[1,1],.001)
        self.assertLess(v[1,2],.002)
        p,v = step([True,True,False])
        np.testing.assert_allclose(p[1],dp[1])
        np.testing.assert_allclose(v[1],dv[1])
        p,v = step([True,True,True])
        self.assertLess(p[2,1],.002)
        self.assertLess(v[2,2],.004)


if __name__ == "__main__":
    unittest.main()
