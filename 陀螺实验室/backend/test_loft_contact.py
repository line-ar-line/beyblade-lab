"""Analytic smooth-loft checks independent of sampled source CAD construction."""
import math
from pathlib import Path
import tempfile
import unittest

import numpy as np

from .collision import compound_contains,weld_mesh,cache_artifact
from .loft_contact import outer_loft_pieces


def bulged_profile():
    angles=np.linspace(0,360,97)
    heights=np.sort(2*np.cos(np.linspace(0,np.pi,49)))
    return {'units':'mm','innerRadiusMm':24,'anglesDegrees':angles.tolist(),'sections':[{'zMm':float(z),'outerRadiusMm':np.full(97,33-.75*z*z).tolist()} for z in heights]}


class CadLoftTests(unittest.TestCase):
    def test_smooth_bulge_keeps_shoulders_and_hole_with_bounded_support_error(self):
        with tempfile.TemporaryDirectory() as directory:
            pieces,report=outer_loft_pieces(bulged_profile(),Path(directory))
            self.assertEqual(len(pieces),96)
            self.assertLessEqual(report['maximumPieceVertices'],102)
            occupied=compound_contains(pieces,[[0,0,0],[25,0,0],[33.1,0,0],[32.9,0,0],[32,0,1.8]])
            self.assertEqual(occupied.tolist(),[False,True,False,True,False])
            for vertices,faces in pieces:
                self.assertTrue(weld_mesh(vertices,faces)[2])
            points=np.concatenate([vertices for vertices,_ in pieces])
            random=np.random.default_rng(829512)
            for _ in range(100):
                azimuth=random.uniform(0,2*np.pi);beta=random.uniform(.05,np.pi-.05)
                radial=math.sin(beta);vertical=math.cos(beta)
                direction=np.array([radial*math.cos(azimuth),radial*math.sin(azimuth),vertical])
                z=float(np.clip(vertical/(1.5*radial),-2,2))
                exact=radial*(33-.75*z*z)+vertical*z
                sampled=float(np.max(points@direction))
                self.assertGreaterEqual(exact+1e-10,sampled)
                self.assertLess(exact-sampled,.021)
            _,cached=outer_loft_pieces(bulged_profile(),Path(directory))
            self.assertEqual(cached['geometryHash'],report['geometryHash'])
            self.assertEqual(cached['cacheHit'],'disk')
            self.assertGreater(len(cache_artifact(report['cacheKey'],report['geometryHash'],Path(directory))),1000)

    def test_outer_strategy_rejects_open_or_unbounded_profile(self):
        profile=bulged_profile();profile['anglesDegrees'][-1]=359
        with self.assertRaisesRegex(ValueError,'闭合'):outer_loft_pieces(profile)
        profile=bulged_profile();profile['sections'][0]['outerRadiusMm'][0]=23
        with self.assertRaisesRegex(ValueError,'半径'):outer_loft_pieces(profile)


if __name__=='__main__':unittest.main()
