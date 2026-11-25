"""Read-only independent audit of the four final Smooth V2 library STEPs.

Uses saved OCC B-rep geometry, not the CAD generator or its validation files.
All output is confined to this independent validation directory.
"""
from pathlib import Path
from collections import Counter
import hashlib
import itertools
import json
import math

import cadquery as cq
import numpy as np
from OCP.BRepAdaptor import BRepAdaptor_Surface
from OCP.BRepGProp import BRepGProp
from OCP.GProp import GProp_GProps
from OCP.GeomAbs import GeomAbs_BSplineSurface, GeomAbs_BezierSurface, GeomAbs_SurfaceOfRevolution
from OCP.gp import gp_Pnt, gp_Vec

from _surface_math import (face_data, differential, second_form_in_common_frame,
                           angle, seams, nonzero_sign_changes, polar_u,
                           protected_comparison)

ROOT = Path('/Users/linearline/工学创新实践/战斗陀螺项目')
OUT = Path(__file__).resolve().parent
BASE = ROOT / 'STEP零件库/part1/打印适配基准/part1_参数化基准.step'
LIB = ROOT / 'STEP零件库/part1/光顺曲面V2'
FILES = {
    'p1-smooth-low': LIB / 'part1_低腹圆肩.step',
    'p1-smooth-mid': LIB / 'part1_中腹鼓形.step',
    'p1-smooth-high': LIB / 'part1_高腹收腰.step',
    'p1-smooth-triwave': LIB / 'part1_三瓣流线.step',
}
VOLUME_TARGETS_MM3 = {'p1-smooth-low': 6200., 'p1-smooth-mid': 6000.,
                      'p1-smooth-high': 5800., 'p1-smooth-triwave': 5900.}


def skin_faces(shape):
    kinds = {GeomAbs_BSplineSurface, GeomAbs_BezierSurface, GeomAbs_SurfaceOfRevolution}
    result = []
    for i, face in enumerate(shape.Faces()):
        b = face.BoundingBox()
        if (BRepAdaptor_Surface(face.wrapped).GetType() in kinds and face.Area() > 100
                and b.zmin >= .79 and b.zmax <= 7.41):
            result.append((i, face))
    return result


def representation(surface):
    kind = surface.GetType()
    if kind == GeomAbs_SurfaceOfRevolution:
        curve = surface.BasisCurve()
        ty = str(curve.GetType())
        report = {'type': 'surface_of_revolution', 'basisType': ty,
                  'basisContinuity': str(curve.Continuity())}
        if 'BSpline' in ty:
            c = curve.BSpline()
            cont = min([c.Degree() - c.Multiplicity(i) for i in range(2, c.NbKnots())], default=99)
            weights = [c.Weight(i) for i in range(1, c.NbPoles() + 1)]
            report.update(basisDegree=c.Degree(), basisPoles=c.NbPoles(), basisKnots=c.NbKnots(),
                          minInternalKnotContinuity=cont, positiveWeights=min(weights) > 0,
                          weightsRange=[min(weights), max(weights)])
        elif 'Bezier' in ty:
            c = curve.Bezier()
            weights = [c.Weight(i) for i in range(1, c.NbPoles() + 1)]
            report.update(basisDegree=c.Degree(), basisPoles=c.NbPoles(), basisKnots=2,
                          minInternalKnotContinuity=99, positiveWeights=min(weights) > 0,
                          weightsRange=[min(weights), max(weights)])
        else:
            report.update(minInternalKnotContinuity=99, positiveWeights=True)
        return report
    su = surface.BSpline() if kind == GeomAbs_BSplineSurface else surface.Bezier()
    weights = [su.Weight(i, j) for i in range(1, su.NbUPoles() + 1)
               for j in range(1, su.NbVPoles() + 1)]
    ku = su.NbUKnots() if kind == GeomAbs_BSplineSurface else 2
    kv = su.NbVKnots() if kind == GeomAbs_BSplineSurface else 2
    cont = min([su.UDegree() - su.UMultiplicity(i) for i in range(2, ku)]
               + [su.VDegree() - su.VMultiplicity(i) for i in range(2, kv)], default=99)
    return {'type': 'bspline_or_bezier_patch', 'degreeUV': [su.UDegree(), su.VDegree()],
            'polesUV': [su.NbUPoles(), su.NbVPoles()], 'knotsUV': [ku, kv],
            'minInternalKnotContinuity': cont, 'positiveWeights': min(weights) > 0,
            'weightsRange': [min(weights), max(weights)]}


def forms_at(surface, u, v):
    point = gp_Pnt()
    du, dv, duu, dvv, duv = [gp_Vec() for _ in range(5)]
    surface.D2(u, v, point, du, dv, duu, dvv, duv)
    normal = du.Crossed(dv)
    normal.Normalize()
    if normal.Dot(gp_Vec(point.X(), point.Y(), 0)) < 0:
        normal.Reverse()
    return point, {'normal': normal, 'du': du, 'dv': dv,
                   'E': du.SquareMagnitude(), 'F': du.Dot(dv), 'G': dv.SquareMagnitude(),
                   'L': normal.Dot(duu), 'M': normal.Dot(duv), 'N': normal.Dot(dvv)}


def periodic_seam(surface):
    if not surface.IsUClosed():
        return None
    u0, u1 = surface.FirstUParameter(), surface.LastUParameter()
    v0, v1 = surface.FirstVParameter(), surface.LastVParameter()
    eps = (u1 - u0) * 1e-9
    positions, normals, tensors = [], [], []
    for v in np.linspace(v0, v1, 97):
        a0 = surface.Value(u0, v)
        b0 = surface.Value(u1, v)
        positions.append(a0.Distance(b0))
        _, a = forms_at(surface, u0 + eps, v)
        _, b = forms_at(surface, u1 - eps, v)
        tangent = gp_Vec(*a['dv'].Coord())
        tangent.Normalize()
        across = a['normal'].Crossed(tangent)
        across.Normalize()
        ta = second_form_in_common_frame(a, tangent, across)
        tb = second_form_in_common_frame(b, tangent, across)
        normals.append(angle(a['normal'], b['normal']))
        tensors.append(max(abs(x - y) for x, y in zip(ta, tb)))
    return {'maxPositionErrorMm': max(positions), 'maxOneSidedNormalJumpDeg': max(normals),
            'maxOneSidedSecondFormJumpPerMm': max(tensors), 'oneSidedUOffset': eps}


def refine_max_curvature(surface, sample_sites, sample_values, is_revolution):
    from scipy.optimize import minimize, minimize_scalar
    u0, u1 = surface.FirstUParameter(), surface.LastUParameter()
    v0, v1 = surface.FirstVParameter(), surface.LastVParameter()
    def value(u, v):
        return max(abs(k) for k in differential(surface, u, v)['k'])
    j = int(np.argmax(sample_values))
    best = (sample_values[j], sample_sites[j])
    searches = []
    if is_revolution:
        sites, vals = sample_sites[:401], sample_values[:401]
        for j in range(1, len(vals) - 1):
            if vals[j] < vals[j - 1] or vals[j] < vals[j + 1]:
                continue
            u = sites[j][0]
            fit = minimize_scalar(lambda v: -value(u, v),
                                  bounds=(sites[j - 1][1], sites[j + 1][1]),
                                  method='bounded', options={'xatol': 1e-13})
            searches.append(bool(fit.success))
            if -fit.fun > best[0]:
                best = (-float(fit.fun), (float(u), float(fit.x)))
    else:
        seeds = []
        for j in np.argsort(sample_values)[::-1]:
            u, v = sample_sites[int(j)]
            if any(abs(u - a) < (u1 - u0) / 20 and abs(v - b) < (v1 - v0) / 40 for a, b in seeds):
                continue
            seeds.append((u, v))
            if len(seeds) >= 8:
                break
        for seed in seeds:
            fit = minimize(lambda uv: -value(*uv), seed, method='Nelder-Mead',
                           bounds=[(u0, u1), (v0, v1)],
                           options={'xatol': 1e-11, 'fatol': 1e-11, 'maxiter': 700})
            searches.append(bool(fit.success))
            if -fit.fun > best[0]:
                best = (-float(fit.fun), (float(fit.x[0]), float(fit.x[1])))
    d = differential(surface, *best[1])
    return {'gridMaxAbsPrincipalCurvaturePerMm': max(sample_values),
            'refinedMaxAbsPrincipalCurvaturePerMm': best[0],
            'minPrincipalCurvatureRadiusMm': 1 / best[0] if best[0] else None,
            'peakParameterUV': list(best[1]), 'peakZMm': d['z'], 'peakRadiusMm': d['r'],
            'localSearchCount': len(searches), 'allLocalSearchesConverged': all(searches)}


def analyze_skin(skins):
    patches, boundaries, traces = [], [], []
    for i, face in skins:
        s = BRepAdaptor_Surface(face.wrapped)
        rep = representation(s)
        u0, u1 = s.FirstUParameter(), s.LastUParameter()
        v0, v1 = s.FirstVParameter(), s.LastVParameter()
        meridians = 9 if rep['type'] == 'surface_of_revolution' else 81
        samples, sites, extrema, inflections = [], [], [], []
        for j, u in enumerate(np.linspace(u0, u1, meridians)):
            p = s.Value(u, (v0 + v1) / 2)
            theta = math.atan2(p.Y(), p.X())
            guess = u
            rows = []
            for v in np.linspace(v0, v1, 401):
                guess = polar_u(s, v, theta, guess)
                rows.append(differential(s, guess, v))
                sites.append((float(guess), float(v)))
            samples.extend(rows)
            extrema.append(nonzero_sign_changes([d['slope'] for d in rows]))
            inflections.append(nonzero_sign_changes([d['second'] for d in rows]))
            if (rep['type'] == 'surface_of_revolution' and j == 0) or j in {0, 27, 54}:
                traces.append({'faceIndex': i, 'thetaDeg': math.degrees(theta),
                               'rows': [{k: d[k] for k in ['r', 'z', 'slope', 'second']} for d in rows]})
        for v in [v0, v1]:
            at = s.Value((u0 + u1) / 2, v).Z()
            z, r, slope = (.8, 12., 0.) if at < 4.1 else (7.4, 14.9, 1.)
            errors, slope_errors, seconds, normals = [], [], [], []
            for u in np.linspace(u0, u1, 97):
                d = differential(s, u, v)
                p = s.Value(u, v)
                expected_normal = gp_Vec(p.X() / d['r'], p.Y() / d['r'], -slope)
                expected_normal.Normalize()
                errors.append(math.hypot(d['r'] - r, d['z'] - z))
                slope_errors.append(abs(d['slope'] - slope))
                seconds.append(abs(d['second']))
                normals.append(angle(d['normal'], expected_normal))
            boundaries.append({'faceIndex': i, 'expectedZMm': z,
                               'maxPositionErrorMm': max(errors), 'maxRadialSlopeError': max(slope_errors),
                               'maxAbsSecondRadialDerivativePerMm': max(seconds),
                               'maxNormalErrorDeg': max(normals)})
        patches.append({'faceIndex': i, **face_data(face), 'representation': rep,
                        'parameterRangeUV': [[u0, u1], [v0, v1]],
                        'minJacobian': min(d['jacobian'] for d in samples),
                        'radiusRangeMm': [min(d['r'] for d in samples), max(d['r'] for d in samples)],
                        'radialSlopeRange': [min(d['slope'] for d in samples), max(d['slope'] for d in samples)],
                        'radialSecondDerivativeRangePerMm': [min(d['second'] for d in samples), max(d['second'] for d in samples)],
                        'principalCurvatureRangePerMm': [min(min(d['k']) for d in samples), max(max(d['k']) for d in samples)],
                        'maxAbsAngularDriftPerMm': max(abs(d['thetaSlope']) for d in samples),
                        'maxRadialExtremaPerMeridian': max(extrema), 'maxInflectionsPerMeridian': max(inflections),
                        'curvatureExtremumSearch': refine_max_curvature(s, sites,
                            [max(abs(k) for k in d['k']) for d in samples],
                            rep['type'] == 'surface_of_revolution'),
                        'periodicUSelfSeam': periodic_seam(s)})
    return patches, boundaries, traces


def mass_properties(shape):
    props = GProp_GProps()
    error = BRepGProp.VolumeProperties_s(shape.wrapped, props, 1e-10, False, False)
    center = props.CentreOfMass()
    return {'volumeMm3': props.Mass(), 'uniformDensityCOMMm': list(center.Coord()),
            'radialCOMOffsetMm': math.hypot(center.X(), center.Y()),
            'integrationRelativeErrorEstimate': error,
            'cqDefaultVolumeMm3ForReference': shape.Volume()}


def sector_mass_properties(shape):
    """Actual B-rep wedge decomposition, avoiding full-revolution integration bias."""
    volume = 0.
    moment = np.zeros(3)
    rows = []
    for j in range(8):
        wedge = cq.Solid.makeCylinder(50, 22, cq.Vector(0, 0, -1),
                                     cq.Vector(0, 0, 1), 45).rotate((0, 0, 0), (0, 0, 1), j * 45)
        piece = shape.intersect(wedge)
        props = GProp_GProps()
        error = BRepGProp.VolumeProperties_s(piece.wrapped, props, 1e-10, False, False)
        v = props.Mass()
        com = np.array(props.CentreOfMass().Coord())
        volume += v
        moment += v * com
        rows.append({'sectorIndex': j, 'startAngleDeg': j * 45,
                     'volumeMm3': v, 'COMMm': com.tolist(), 'isValid': piece.isValid(),
                     'integrationRelativeErrorEstimate': error})
    center = moment / volume
    return {'volumeMm3': volume, 'uniformDensityCOMMm': center.tolist(),
            'radialCOMOffsetMm': float(np.hypot(*center[:2])),
            'method': 'Sum of 8 actual saved-B-rep 45deg wedge intersections; adaptive OCC volume integration at 1e-10.',
            'allSectorsValidPositive': all(r['isValid'] and r['volumeMm3'] > 0 for r in rows),
            'sectors': rows}


def mass_from_saved_skin_quadrature(skins, baseline_mass):
    """Integrate added radial shell from actual surfaces, not design formulas.

    The baseline outer circle is R12 below Z4.5, then the original 45deg cone.
    Baseline containment and protected upper geometry are verified separately.
    """
    from scipy.optimize import brentq
    nodes, weights = np.polynomial.legendre.leggauss(32)
    sums = np.zeros(4)  # volume and first moments x,y,z
    max_z_u, min_abs_z_v = 0., math.inf
    for _, face in skins:
        surface = BRepAdaptor_Surface(face.wrapped)
        u0, u1 = surface.FirstUParameter(), surface.LastUParameter()
        v0, v1 = surface.FirstVParameter(), surface.LastVParameter()
        umid = (u0 + u1) / 2
        split = brentq(lambda v: surface.Value(umid, v).Z() - 4.5, v0, v1)
        for va, vb in [(v0, split), (split, v1)]:
            for un, uw in zip(nodes, weights):
                u = (u0 + u1) / 2 + un * (u1 - u0) / 2
                for vn, vw in zip(nodes, weights):
                    v = (va + vb) / 2 + vn * (vb - va) / 2
                    p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
                    surface.D1(u, v, p, du, dv)
                    x, y, z = p.Coord()
                    r = math.hypot(x, y)
                    base_r = max(12., z + 7.5)
                    tu = (x * du.Y() - y * du.X()) / (r * r)
                    tv = (x * dv.Y() - y * dv.X()) / (r * r)
                    jac = abs(tu * dv.Z() - tv * du.Z())
                    factor = jac * uw * vw * (u1 - u0) * (vb - va) / 4
                    area = (r * r - base_r * base_r) / 2
                    sums += factor * np.array([area, x / r * (r ** 3 - base_r ** 3) / 3,
                                               y / r * (r ** 3 - base_r ** 3) / 3, z * area])
                    max_z_u = max(max_z_u, abs(du.Z()))
                    min_abs_z_v = min(min_abs_z_v, abs(dv.Z()))
    total = baseline_mass['volumeMm3'] + sums[0]
    first_moments = (np.array(baseline_mass['uniformDensityCOMMm']) * baseline_mass['volumeMm3']
                     + sums[1:])
    return {'volumeMm3': float(total), 'uniformDensityCOMMm': (first_moments / total).tolist(),
            'addedShellVolumeMm3': float(sums[0]), 'addedShellFirstMomentsMm4': sums[1:].tolist(),
            'gaussPointsPerPatchAndVSegment': [32, 32], 'vBreakAtOriginalConeStartZMm': 4.5,
            'maxAbsZDerivativeU': max_z_u, 'minAbsZDerivativeV': min_abs_z_v,
            'method': 'Integrates actual saved-STEP radial shell in physical theta,z using D1 Jacobian. Does not evaluate generator equations.'}


def original_small_interface_radii(base):
    rows = []
    for i, face in enumerate(base.Faces()):
        s = BRepAdaptor_Surface(face.wrapped)
        if face.geomType() != 'CYLINDER':
            continue
        radius = s.Cylinder().Radius()
        if radius <= 2:
            rows.append({'baselineFaceIndex': i, 'analyticRadiusMm': radius,
                         'absNonzeroPrincipalCurvaturePerMm': 1 / radius,
                         **face_data(face)})
    return {'scope': 'Original printed-baseline small cylindrical interface rounds, listed separately and excluded from new-skin curvature gate.',
            'faces': rows, 'minAnalyticRadiusMm': min(r['analyticRadiusMm'] for r in rows) if rows else None}


def audit_part(ident, path, base):
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    shape = cq.importers.importStep(str(path)).val()
    box = shape.BoundingBox()
    skins = skin_faces(shape)
    patches, boundaries, traces = analyze_skin(skins)
    joins = seams(shape, skins)
    masks = protected_comparison(base, shape)
    missing = base.cut(shape).Volume()
    tiny = [{'faceIndex': i, **face_data(f)} for i, f in enumerate(shape.Faces()) if f.Area() < 1e-4]
    caps = []
    for i, f in enumerate(shape.Faces()):
        d = face_data(f)
        if (f.geomType() == 'PLANE' and d['xyReachMm'] > 10.4
                and d['zRangeMm'][0] >= .79 and d['zRangeMm'][1] <= 7.41
                and d['zRangeMm'][1] - d['zRangeMm'][0] < 1e-5):
            caps.append({'faceIndex': i, **d})
    raw_single_pass_mass = mass_properties(shape)
    mass = sector_mass_properties(shape)
    quadrature = mass_from_saved_skin_quadrature(skins, mass_properties(base))
    mass_volume_difference = abs(mass['volumeMm3'] - quadrature['volumeMm3'])
    mass_com_difference = max(abs(a - b) for a, b in zip(mass['uniformDensityCOMMm'], quadrature['uniformDensityCOMMm']))
    min_curve_radius = min(p['curvatureExtremumSearch']['minPrincipalCurvatureRadiusMm'] for p in patches) if patches else 0
    periodic = [p['periodicUSelfSeam'] for p in patches if p['periodicUSelfSeam']]
    gates = {
        'valid_one_solid_one_closed_shell': shape.isValid() and len(shape.Solids()) == len(shape.Shells()) == 1 and shape.Shells()[0].wrapped.Closed(),
        'height_and_bottom_unchanged': abs(box.zlen - 17.1) <= 1e-6 and abs(box.zmin) <= 1e-6,
        'protected_three_and_upper_7_4_regions_unchanged': all(max(x['baselineMinusCandidateMm3'], x['candidateMinusBaselineMm3']) <= 1e-6 for x in masks),
        'contains_all_baseline_material': missing <= 1e-6,
        'no_tiny_faces_or_edges': not tiny and min(e.Length() for e in shape.Edges()) > 1e-5,
        'no_horizontal_external_caps_in_modified_band': not caps,
        'skin_interiors_C2_or_better_and_regular': bool(patches) and all(p['representation']['minInternalKnotContinuity'] >= 2 and p['representation']['positiveWeights'] and p['minJacobian'] > 1e-8 for p in patches),
        'new_skin_min_curvature_radius_at_least_0_6_mm': min_curve_radius >= .6 - 1e-7,
        'end_position_under_1eMinus5_mm': bool(boundaries) and max(b['maxPositionErrorMm'] for b in boundaries) <= 1e-5,
        'end_normals_under_0_05_deg': bool(boundaries) and max(b['maxNormalErrorDeg'] for b in boundaries) <= .05,
        'end_second_radial_derivative_under_1eMinus4_per_mm': bool(boundaries) and max(b['maxAbsSecondRadialDerivativePerMm'] for b in boundaries) <= 1e-4,
        'all_shared_seams_G1_including_planes': bool(joins) and max(j['maxNormalJumpDeg'] for j in joins) <= .05,
        'all_shared_seams_G2_in_common_tangent_frame': bool(joins) and max(j['maxSecondFundamentalFormJumpPerMm'] for j in joins) <= 1e-4,
        'closed_U_seams_G2': all(j['maxPositionErrorMm'] <= 1e-5 and j['maxOneSidedNormalJumpDeg'] <= .05 and j['maxOneSidedSecondFormJumpPerMm'] <= 1e-4 for j in periodic),
        'individual_volume_target_within_0_05_mm3': abs(mass['volumeMm3'] - VOLUME_TARGETS_MM3[ident]) <= .05,
        'all_mass_integration_sectors_valid_positive': mass['allSectorsValidPositive'],
        'direct_volume_and_saved_skin_quadrature_agree_0_01_mm3': mass_volume_difference <= .01,
        'direct_COM_and_saved_skin_quadrature_agree_1eMinus5_mm': mass_com_difference <= 1e-5,
        'radial_COM_under_0_005_mm': mass['radialCOMOffsetMm'] <= .005,
        'file_stable_during_audit': hashlib.sha256(path.read_bytes()).hexdigest() == digest,
    }
    result = {'id': ident, 'path': str(path), 'sha256': digest, 'byteCount': path.stat().st_size,
              'allGatesPass': all(gates.values()), 'gates': gates,
              'faceCount': len(shape.Faces()), 'shellClosedFlags': [s.wrapped.Closed() for s in shape.Shells()],
              'bboxMm': {'x': box.xlen, 'y': box.ylen, 'z': box.zlen, 'zmin': box.zmin, 'zmax': box.zmax},
              'massProperties': mass, 'baselineMissingVolumeMm3': missing,
              'globalSinglePassMassPropertiesForDiagnosis': raw_single_pass_mass,
              'volumeTargetMm3': VOLUME_TARGETS_MM3[ident],
              'savedSkinMassQuadrature': quadrature,
              'massCrosscheckAbsVolumeDifferenceMm3': mass_volume_difference,
              'massCrosscheckMaxAbsCOMDifferenceMm': mass_com_difference,
              'newSkinMinPrincipalCurvatureRadiusMm': min_curve_radius,
              'newSkinMaxAbsPrincipalCurvaturePerMm': 1 / min_curve_radius if min_curve_radius else None,
              'newSkinPreferredRadius0_8Mm': min_curve_radius >= .8,
              'newSkinPreferredRadius1Mm': min_curve_radius >= 1,
              'curvatureScope': 'New external skin only, Z0.8..7.4; unchanged original interface fillets are excluded.',
              'protectedRegions': masks, 'tinyFaces': tiny, 'horizontalExternalCaps': caps,
              'minFaceAreaMm2': min(f.Area() for f in shape.Faces()),
              'minEdgeLengthMm': min(e.Length() for e in shape.Edges()),
              'outerSkin': patches, 'endBoundaryConditions': boundaries, 'sharedSeamsIncludingPlanes': joins,
              'sharedSeamTypeCounts': dict(Counter('/'.join(sorted(j['faceKinds'])) for j in joins))}
    (OUT / f'{ident}_independent.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n')
    return result, traces


def plot_traces(all_traces):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    fig, axes = plt.subplots(3, 1, figsize=(11, 10), sharex=True, constrained_layout=True)
    colors = ['#1675b9', '#d68b26', '#b14a66', '#398658']
    for (ident, traces), color in zip(all_traces.items(), colors):
        for j, trace in enumerate(traces):
            rows = trace['rows']
            for ax, key in zip(axes, ['r', 'slope', 'second']):
                ax.plot([d['z'] for d in rows], [d[key] for d in rows], color=color,
                        lw=1.8 if j == 0 else .85, alpha=1 if j == 0 else .35,
                        label=ident if j == 0 else None)
    z = np.linspace(.8, 7.4, 300)
    axes[0].plot(z, np.maximum(12., z + 7.5), ':', color='#333333', label='Printed P1 baseline envelope')
    axes[0].set_ylabel('Radius (mm)')
    axes[1].set_ylabel('dr / dz')
    axes[2].set_ylabel('d2r / dz2 (1/mm)')
    axes[2].set_xlabel('Z (mm)')
    axes[0].set_title('Saved STEP: fixed physical polar-angle meridians and exact D1/D2')
    axes[0].legend(ncol=2, fontsize=9)
    for ax in axes:
        ax.grid(alpha=.2)
    fig.savefig(OUT / 'four_saved_steps_meridians.png', dpi=170)
    plt.close(fig)


def main():
    for p in FILES.values():
        if not p.is_file():
            raise FileNotFoundError(f'Final STEP not yet available: {p}')
    base = cq.importers.importStep(str(BASE)).val()
    parts, traces = [], {}
    for ident, path in FILES.items():
        result, curve_traces = audit_part(ident, path, base)
        parts.append(result)
        traces[ident] = curve_traces
        print(ident, 'gates=', result['allGatesPass'], 'V=', result['massProperties']['volumeMm3'],
              'COM=', result['massProperties']['uniformDensityCOMMm'], flush=True)
    zcom = {p['id']: p['massProperties']['uniformDensityCOMMm'][2] for p in parts}
    vols = [p['massProperties']['volumeMm3'] for p in parts]
    differences = [{'a': a, 'b': b, 'absCOMzDifferenceMm': abs(zcom[a] - zcom[b])}
                   for a, b in itertools.combinations(zcom, 2)]
    gates = {
        'all_four_individual_audits_pass': all(p['allGatesPass'] for p in parts),
        'low_mid_high_COM_order': zcom['p1-smooth-low'] < zcom['p1-smooth-mid'] < zcom['p1-smooth-high'],
        'all_four_COMz_distinct_at_0_001_mm': min(d['absCOMzDifferenceMm'] for d in differences) >= .001,
        'all_final_hashes_still_match': all(hashlib.sha256(Path(p['path']).read_bytes()).hexdigest() == p['sha256'] for p in parts),
    }
    report = {'kind': 'independent-saved-step-smooth-v2-audit',
              'allGatesPass': all(gates.values()), 'batchGates': gates,
              'baseline': {'path': str(BASE), 'sha256': hashlib.sha256(BASE.read_bytes()).hexdigest(),
                           'massProperties': mass_properties(base),
                           'originalSmallInterfaceRadii': original_small_interface_radii(base)},
              'parts': parts, 'COMzPairwiseDifferences': differences,
              'volumeSpreadMm3': max(vols) - min(vols),
              'volumeTargetsMm3': VOLUME_TARGETS_MM3,
              'volumeInterpretation': 'These four designs intentionally have different volumes and therefore different masses at common material density. This is not an equal-volume comparison.',
              'newSkinCurvatureRadiusGateMm': .6,
              'COMInterpretation': 'Smoothness takes priority over a large COM gap. Actual differences are reported; no minimum 0.1mm spacing is demanded.',
              'method': 'Final saved B-rep only; actual D1/D2, fixed physical polar angle, common-tangent-frame second fundamental form; no generator imports.',
              'continuityMeaning': 'Positive-weight Bezier interiors (or smooth revolution of such a basis) are C-infinity; G2 joins are checked numerically in physical tangent frames. No global shared C2 parameter coordinates are asserted.',
              'shapeInterpretation': 'Smooth intended waists may have negative radial slope; this is reported without treating every designed waist as an interpolation error.',
              'sampling': {'meridiansPerRevolution': 9, 'meridiansPerNonAxisPatch': 81,
                           'pointsPerMeridian': 401, 'samplesPerEndBoundary': 97, 'samplesPerSharedEdge': 25},
              'limits': 'Finite sampling supports the differential checks; no performance or battle-result claim is inferred from COM alone.'}
    (OUT / 'four_final_steps_independent_audit.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    plot_traces(traces)
    print(json.dumps({'allGatesPass': report['allGatesPass'], 'batchGates': gates,
                      'COMzMm': zcom, 'volumeSpreadMm3': report['volumeSpreadMm3']}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
