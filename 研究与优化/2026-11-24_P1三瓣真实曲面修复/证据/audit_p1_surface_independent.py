"""Independent audit of the saved P1-3L STEP; no generator imports.

All continuity/curvature results below use OCC's actual B-rep D1/D2.
The auditor selects the main outer skin by geometry, includes its PLANAR
neighbors, and separately checks both protected regions and boundaries.
"""
from pathlib import Path
import argparse
import hashlib
import json
import math

import cadquery as cq
import numpy as np
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
from OCP.gp import gp_Pnt, gp_Vec

ROOT = Path('/Users/linearline/工学创新实践/战斗陀螺项目')
STUDY = ROOT / '研究与优化/2026-11-24_P1三瓣真实曲面修复'
BASE = ROOT / 'STEP零件库/part1/打印适配基准/part1_参数化基准.step'
OLD = STUDY / '旧件归档/part1_三瓣弧肩外壳_修复前.step'


def face_data(face):
    box = face.BoundingBox()
    return {'kind': face.geomType(), 'areaMm2': face.Area(),
            'zRangeMm': [box.zmin, box.zmax],
            'xyReachMm': max(abs(box.xmin), abs(box.xmax), abs(box.ymin), abs(box.ymax))}


def main_skins(shape):
    return [(i, face) for i, face in enumerate(shape.Faces())
            if face.geomType() == 'BSPLINE' and face.Area() > 100
            and face.BoundingBox().zmin >= .7 and face.BoundingBox().zmax <= 10.1]


def differential(surface, u, v):
    point = gp_Pnt()
    du, dv, duu, dvv, duv = [gp_Vec() for _ in range(5)]
    surface.D2(u, v, point, du, dv, duu, dvv, duv)
    x, y, z = point.Coord()
    r = math.hypot(x, y)
    normal = du.Crossed(dv)
    jacobian = normal.Magnitude()
    normal.Normalize()
    if normal.Dot(gp_Vec(x, y, 0)) < 0:
        normal.Reverse()
    e, f, g = du.SquareMagnitude(), du.Dot(dv), dv.SquareMagnitude()
    ll, mm, nn = normal.Dot(duu), normal.Dot(duv), normal.Dot(dvv)
    den = e * g - f * f
    mean = (e * nn + g * ll - 2 * f * mm) / (2 * den)
    gauss = (ll * nn - mm * mm) / den
    spread = math.sqrt(max(0., mean * mean - gauss))
    ru = (x * du.X() + y * du.Y()) / r
    rv = (x * dv.X() + y * dv.Y()) / r
    ruu = (du.X() ** 2 + du.Y() ** 2 + x * duu.X() + y * duu.Y() - ru ** 2) / r
    rvv = (dv.X() ** 2 + dv.Y() ** 2 + x * dvv.X() + y * dvv.Y() - rv ** 2) / r
    ruv = (du.X() * dv.X() + du.Y() * dv.Y() + x * duv.X() + y * duv.Y() - ru * rv) / r
    tu = (x * du.Y() - y * du.X()) / r ** 2
    tv = (x * dv.Y() - y * dv.X()) / r ** 2
    tuu = (x * duu.Y() - y * duu.X()) / r ** 2 - 2 * tu * ru / r
    tvv = (x * dvv.Y() - y * dvv.X()) / r ** 2 - 2 * tv * rv / r
    tuv = (dv.X() * du.Y() + x * duv.Y() - dv.Y() * du.X() - y * duv.X()) / r ** 2 - 2 * tu * rv / r
    # Invert (u,v)->(theta,z): unlike constant-u isocurves, these derivatives
    # are at constant *physical* polar angle, even in the old harmonized loft.
    det = tu * dv.Z() - tv * du.Z()
    udot, vdot = -tv / det, tu / det
    theta_acc = tuu * udot ** 2 + 2 * tuv * udot * vdot + tvv * vdot ** 2
    z_acc = duu.Z() * udot ** 2 + 2 * duv.Z() * udot * vdot + dvv.Z() * vdot ** 2
    uddot = (-dv.Z() * theta_acc + tv * z_acc) / det
    vddot = (du.Z() * theta_acc - tu * z_acc) / det
    slope = ru * udot + rv * vdot
    second = (ruu * udot ** 2 + 2 * ruv * udot * vdot + rvv * vdot ** 2
              + ru * uddot + rv * vddot)
    theta_slope = (x * dv.Y() - y * dv.X()) / (r * r * dv.Z())
    return {'r': r, 'z': z, 'slope': slope, 'second': second,
            'normal': normal, 'k': sorted([mean - spread, mean + spread]),
            'thetaSlope': theta_slope, 'jacobian': jacobian}


def projected_differential(face, point):
    projection = GeomAPI_ProjectPointOnSurf(point, BRep_Tool.Surface_s(face.wrapped))
    u, v = projection.LowerDistanceParameters()
    surface = BRepAdaptor_Surface(face.wrapped)
    # Analytic planes/cylinders have a parameter direction with dz=0; use the
    # fundamental forms directly here instead of a meridian-specific quotient.
    p = gp_Pnt()
    du, dv, duu, dvv, duv = [gp_Vec() for _ in range(5)]
    surface.D2(u, v, p, du, dv, duu, dvv, duv)
    normal = du.Crossed(dv)
    normal.Normalize()
    if normal.Dot(gp_Vec(point.X(), point.Y(), 0)) < 0:
        normal.Reverse()
    e, f, g = du.SquareMagnitude(), du.Dot(dv), dv.SquareMagnitude()
    ll, mm, nn = normal.Dot(duu), normal.Dot(duv), normal.Dot(dvv)
    den = e * g - f * f
    mean = (e * nn + g * ll - 2 * f * mm) / (2 * den)
    gauss = (ll * nn - mm * mm) / den
    spread = math.sqrt(max(0., mean * mean - gauss))
    return {'normal': normal, 'k': sorted([mean - spread, mean + spread]),
            'distance': projection.LowerDistance(), 'du': du, 'dv': dv,
            'E': e, 'F': f, 'G': g, 'L': ll, 'M': mm, 'N': nn}


def second_form_in_common_frame(data, tangent1, tangent2):
    den = data['E'] * data['G'] - data['F'] ** 2
    def coordinates(w):
        a, b = data['du'].Dot(w), data['dv'].Dot(w)
        return ((data['G'] * a - data['F'] * b) / den,
                (data['E'] * b - data['F'] * a) / den)
    a1, b1 = coordinates(tangent1)
    a2, b2 = coordinates(tangent2)
    def form(a, b, c, d):
        return data['L'] * a * c + data['M'] * (a * d + b * c) + data['N'] * b * d
    return [form(a1, b1, a1, b1), form(a1, b1, a2, b2), form(a2, b2, a2, b2)]


def angle(a, b):
    return math.degrees(math.acos(max(-1., min(1., a.Dot(b)))))


def seams(shape, skins):
    faces = shape.Faces()
    adjacency = {}
    for i, face in enumerate(faces):
        for edge in face.Edges():
            bucket = adjacency.setdefault(edge.hashCode(), {'edge': edge, 'faces': []})
            if i not in bucket['faces']:
                bucket['faces'].append(i)
    chosen = {i for i, _ in skins}
    rows = []
    for bucket in adjacency.values():
        ids = bucket['faces']
        if len(ids) != 2 or not chosen.intersection(ids):
            continue
        edge = bucket['edge']
        curve = BRepAdaptor_Curve(edge.wrapped)
        first, last = curve.FirstParameter(), curve.LastParameter()
        normals, curvature, tensors, distances = [], [], [], []
        for t in np.linspace(.025, .975, 25):
            p, tangent = gp_Pnt(), gp_Vec()
            curve.D1(first + t * (last - first), p, tangent)
            a = projected_differential(faces[ids[0]], p)
            b = projected_differential(faces[ids[1]], p)
            # Curvature signs at a horizontal old end cap depend on its plane
            # orientation; the discontinuity remains visible in the normals.
            normals.append(angle(a['normal'], b['normal']))
            curvature.append(max(abs(x - y) for x, y in zip(a['k'], b['k'])))
            tangent.Normalize()
            across = a['normal'].Crossed(tangent)
            across.Normalize()
            ta = second_form_in_common_frame(a, tangent, across)
            tb = second_form_in_common_frame(b, tangent, across)
            tensors.append(max(abs(x - y) for x, y in zip(ta, tb)))
            distances.extend([a['distance'], b['distance']])
        box = edge.BoundingBox()
        rows.append({'faceIndices': ids, 'faceKinds': [faces[i].geomType() for i in ids],
                     'lengthMm': edge.Length(), 'zRangeMm': [box.zmin, box.zmax],
                     'maxNormalJumpDeg': max(normals), 'minNormalJumpDeg': min(normals),
                     'maxPrincipalCurvatureJumpPerMm': max(curvature),
                     'maxSecondFundamentalFormJumpPerMm': max(tensors),
                     'maxProjectionDistanceMm': max(distances)})
    return sorted(rows, key=lambda x: -x['maxNormalJumpDeg'])


def nonzero_sign_changes(values, tol=1e-6):
    signs = [1 if x > 0 else -1 for x in values if abs(x) > tol]
    return sum(a != b for a, b in zip(signs, signs[1:]))


def polar_u(surface, v, theta, guess):
    u0, u1 = surface.FirstUParameter(), surface.LastUParameter()
    u = guess
    for _ in range(24):
        p, du, dv = gp_Pnt(), gp_Vec(), gp_Vec()
        surface.D1(u, v, p, du, dv)
        delta = math.atan2(p.Y(), p.X()) - theta
        error = math.atan2(math.sin(delta), math.cos(delta))
        if abs(error) < 1e-12:
            return u
        derivative = (p.X() * du.Y() - p.Y() * du.X()) / (p.X() ** 2 + p.Y() ** 2)
        u = min(u1, max(u0, u - error / derivative))
    raise ValueError(f'Cannot solve fixed physical polar angle at v={v}, theta={theta}')


def surface_metrics(skins):
    patches = []
    boundary = []
    for index, face in skins:
        surface = BRepAdaptor_Surface(face.wrapped)
        su = surface.BSpline()
        weights = [su.Weight(i, j) for i in range(1, su.NbUPoles() + 1)
                   for j in range(1, su.NbVPoles() + 1)]
        u0, u1 = surface.FirstUParameter(), surface.LastUParameter()
        v0, v1 = surface.FirstVParameter(), surface.LastVParameter()
        samples = []
        slope_changes, second_changes = [], []
        for u in np.linspace(u0, u1, 81):
            p = surface.Value(u, (v0 + v1) / 2)
            theta = math.atan2(p.Y(), p.X())
            guess = u
            meridian = []
            for v in np.linspace(v0, v1, 161):
                guess = polar_u(surface, v, theta, guess)
                meridian.append(differential(surface, guess, v))
            samples.extend(meridian)
            slope_changes.append(nonzero_sign_changes([d['slope'] for d in meridian]))
            second_changes.append(nonzero_sign_changes([d['second'] for d in meridian]))
        for v, expected_z, expected_r, expected_slope in [(v0, .8, 12., 0.), (v1, 7.4, 14.9, 1.)]:
            residuals, slopes, seconds, normals = [], [], [], []
            for u in np.linspace(u0, u1, 97):
                d = differential(surface, u, v)
                p = surface.Value(u, v)
                ideal = gp_Vec(p.X() / d['r'], p.Y() / d['r'], -expected_slope)
                ideal.Normalize()
                residuals.append(math.hypot(d['r'] - expected_r, d['z'] - expected_z))
                slopes.append(abs(d['slope'] - expected_slope))
                seconds.append(abs(d['second']))
                normals.append(angle(d['normal'], ideal))
            boundary.append({'faceIndex': index, 'expectedZMm': expected_z,
                             'maxPositionErrorMm': max(residuals),
                             'maxRadialSlopeError': max(slopes),
                             'maxAbsSecondRadialDerivativePerMm': max(seconds),
                             'maxAnalyticNormalErrorDeg': max(normals)})
        patches.append({'faceIndex': index, **face_data(face),
                        'degreeUV': [su.UDegree(), su.VDegree()],
                        'polesUV': [su.NbUPoles(), su.NbVPoles()],
                        'knotsUV': [su.NbUKnots(), su.NbVKnots()],
                        'weightsRange': [min(weights), max(weights)],
                        'positiveRationalWeights': min(weights) > 0,
                        'internalKnotContinuityUV': [
                            min([su.UDegree() - su.UMultiplicity(i) for i in range(2, su.NbUKnots())], default=99),
                            min([su.VDegree() - su.VMultiplicity(i) for i in range(2, su.NbVKnots())], default=99)],
                        'reportedContinuity': str(su.Continuity()),
                        'minJacobian': min(x['jacobian'] for x in samples),
                        'radiusRangeMm': [min(x['r'] for x in samples), max(x['r'] for x in samples)],
                        'radialSlopeRange': [min(x['slope'] for x in samples), max(x['slope'] for x in samples)],
                        'radialSecondDerivativeRangePerMm': [min(x['second'] for x in samples), max(x['second'] for x in samples)],
                        'principalCurvatureRangePerMm': [min(min(x['k']) for x in samples), max(max(x['k']) for x in samples)],
                        'maxAbsAngularDriftPerMm': max(abs(x['thetaSlope']) for x in samples),
                        'maxRadialSlopeSignChangesPerMeridian': max(slope_changes),
                        'maxRadialSecondDerivativeSignChangesPerMeridian': max(second_changes)})
    return patches, boundary


def slab(z0, z1):
    return cq.Solid.makeBox(100, 100, z1 - z0, cq.Vector(-50, -50, z0))


def protected_comparison(base, candidate):
    zones = [('bottom_Z_le_0.8', slab(-1, .8)),
             ('top_Z_ge_10', slab(10, 20)),
             ('center_R_le_10.4', cq.Solid.makeCylinder(10.4, 21, cq.Vector(0, 0, -1))),
             ('stronger_upper_Z_ge_7.4', slab(7.4, 20))]
    rows = []
    for name, zone in zones:
        a, b = base.intersect(zone), candidate.intersect(zone)
        rows.append({'zone': name, 'baselineMinusCandidateMm3': a.cut(b).Volume(),
                     'candidateMinusBaselineMm3': b.cut(a).Volume()})
    return rows


def inventory(path, include_surface=True):
    shape = cq.importers.importStep(str(path)).val()
    box = shape.BoundingBox()
    skins = main_skins(shape)
    patches, boundaries = surface_metrics(skins) if include_surface else ([], [])
    all_faces = [(i, face_data(f)) for i, f in enumerate(shape.Faces())]
    tiny = [{'faceIndex': i, **d} for i, d in all_faces if d['areaMm2'] < 1e-4]
    horizontal_caps = []
    for i, face in enumerate(shape.Faces()):
        d = face_data(face)
        if (face.geomType() == 'PLANE' and d['xyReachMm'] > 10.4
                and d['zRangeMm'][0] >= .79 and d['zRangeMm'][1] <= 7.41
                and d['zRangeMm'][1] - d['zRangeMm'][0] < 1e-5):
            horizontal_caps.append({'faceIndex': i, **d})
    report = {'path': str(path.resolve()), 'sha256': hashlib.sha256(path.read_bytes()).hexdigest(),
              'byteCount': path.stat().st_size, 'isValid': shape.isValid(),
              'solidCount': len(shape.Solids()), 'shellCount': len(shape.Shells()),
              'faceCount': len(shape.Faces()), 'volumeMm3': shape.Volume(),
              'bboxMm': {'x': box.xlen, 'y': box.ylen, 'z': box.zlen, 'zmin': box.zmin, 'zmax': box.zmax},
              'minFaceAreaMm2': min(f.Area() for f in shape.Faces()),
              'minEdgeLengthMm': min(e.Length() for e in shape.Edges()),
              'tinyFacesBelow1eMinus4Mm2': tiny,
              'horizontalExternalCapsInModifiedBand': horizontal_caps,
              'outerSkinPatches': patches, 'outerSkinBoundaryVsProposedG2': boundaries,
              'allSharedSeamsTouchingOuterSkin': seams(shape, skins)}
    return shape, report


def make_plot(old, new, dest):
    import matplotlib
    matplotlib.use('Agg')
    import matplotlib.pyplot as plt
    from scipy.optimize import minimize_scalar

    def meridian_at(skins, theta):
        options = []
        for _, face in skins:
            s = BRepAdaptor_Surface(face.wrapped)
            us = np.linspace(s.FirstUParameter(), s.LastUParameter(), 201)
            def err(u):
                p = s.Value(u, (s.FirstVParameter() + s.LastVParameter()) / 2)
                return abs(math.atan2(math.sin(math.atan2(p.Y(), p.X()) - theta), math.cos(math.atan2(p.Y(), p.X()) - theta)))
            vals = [err(u) for u in us]
            j = int(np.argmin(vals))
            r = minimize_scalar(err, bounds=(us[max(0, j - 1)], us[min(len(us) - 1, j + 1)]), method='bounded', options={'xatol': 1e-13})
            options.append((r.fun, s, r.x))
        _, surface, u = min(options, key=lambda x: x[0])
        rows = []
        for v in np.linspace(surface.FirstVParameter(), surface.LastVParameter(), 401):
            u = polar_u(surface, v, theta, u)
            rows.append(differential(surface, u, v))
        return rows

    fig, axes = plt.subplots(3, 1, figsize=(10.5, 10), sharex=True, constrained_layout=True)
    for theta, color in [(0, '#116bb3'), (math.pi / 6, '#cd7229'), (math.pi / 3, '#27815c')]:
        for shape, style, label in [(old, '--', 'Before'), (new, '-', 'Repaired')]:
            rows = meridian_at(main_skins(shape), theta)
            for ax, key in zip(axes, ['r', 'slope', 'second']):
                ax.plot([r['z'] for r in rows], [r[key] for r in rows], style, color=color,
                        lw=1.7, alpha=.9, label=f'{label}, theta={round(theta * 180 / math.pi)} deg')
    z = np.linspace(.8, 10, 600)
    axes[0].plot(z, np.maximum(12, z + 7.5), ':', color='#333333', label='Printed P1 outer envelope')
    axes[0].set_ylabel('Radius (mm)')
    axes[1].set_ylabel('dr / dz')
    axes[2].set_ylabel('d2r / dz2 (1/mm)')
    axes[2].set_xlabel('Z (mm)')
    axes[0].set_title('Actual STEP surface derivatives; no tessellation or render smoothing')
    axes[0].legend(ncol=2, fontsize=9)
    for ax in axes:
        ax.grid(alpha=.2)
        ax.axvline(7.4, color='#888888', lw=.8)
    fig.savefig(dest, dpi=175)
    plt.close(fig)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('candidate', type=Path)
    parser.add_argument('--stem', default='independent_candidate_audit')
    args = parser.parse_args()
    out = STUDY / '证据'
    base, base_report = inventory(BASE, include_surface=False)
    old, old_report = inventory(OLD)
    candidate, candidate_report = inventory(args.candidate)
    comparison = protected_comparison(base, candidate)
    old_comparison = protected_comparison(old, candidate)[:3]
    containment = {'baselineMinusCandidateMm3': base.cut(candidate).Volume(),
                   'candidateMinusBaselineMm3': candidate.cut(base).Volume()}
    skin_seams = candidate_report['allSharedSeamsTouchingOuterSkin']
    boundaries = candidate_report['outerSkinBoundaryVsProposedG2']
    gates = {
        'valid_single_solid_single_shell': candidate_report['isValid'] and candidate_report['solidCount'] == candidate_report['shellCount'] == 1,
        'height_17_1_mm': abs(candidate_report['bboxMm']['z'] - 17.1) <= 1e-6,
        'all_three_protected_regions_unchanged': all(max(x['baselineMinusCandidateMm3'], x['candidateMinusBaselineMm3']) <= 1e-6 for x in comparison[:3]),
        'all_three_protected_regions_unchanged_vs_archived_old': all(max(x['baselineMinusCandidateMm3'], x['candidateMinusBaselineMm3']) <= 1e-6 for x in old_comparison),
        'contains_all_printed_baseline_material': containment['baselineMinusCandidateMm3'] <= 1e-6,
        'stronger_region_above_7_4_unchanged': max(comparison[3]['baselineMinusCandidateMm3'], comparison[3]['candidateMinusBaselineMm3']) <= 1e-6,
        'no_tiny_faces_or_tiny_edges': not candidate_report['tinyFacesBelow1eMinus4Mm2'] and candidate_report['minEdgeLengthMm'] > 1e-5,
        'no_horizontal_external_caps_in_modified_band': not candidate_report['horizontalExternalCapsInModifiedBand'],
        'patch_interiors_at_least_C2': bool(candidate_report['outerSkinPatches']) and all(min(x['internalKnotContinuityUV']) >= 2 and x['minJacobian'] > 1e-8 for x in candidate_report['outerSkinPatches']),
        'four_positive_weight_bezier_patches_smooth_interior': len(candidate_report['outerSkinPatches']) == 4 and all(x['knotsUV'] == [2, 2] and x['positiveRationalWeights'] for x in candidate_report['outerSkinPatches']),
        'boundary_position_error_under_1eMinus5_mm': bool(boundaries) and max(x['maxPositionErrorMm'] for x in boundaries) <= 1e-5,
        'boundary_normal_error_under_0_05_deg': bool(boundaries) and max(x['maxAnalyticNormalErrorDeg'] for x in boundaries) <= .05,
        'boundary_second_radial_derivative_under_1eMinus4_per_mm': bool(boundaries) and max(x['maxAbsSecondRadialDerivativePerMm'] for x in boundaries) <= 1e-4,
        'all_new_seams_including_planes_G1_under_0_05_deg': bool(skin_seams) and max(x['maxNormalJumpDeg'] for x in skin_seams) <= .05,
        'all_new_seams_G2_curvature_jump_under_1eMinus4_per_mm': bool(skin_seams) and max(x['maxPrincipalCurvatureJumpPerMm'] for x in skin_seams) <= 1e-4,
        'all_new_seams_G2_common_frame_second_form_under_1eMinus4_per_mm': bool(skin_seams) and max(x['maxSecondFundamentalFormJumpPerMm'] for x in skin_seams) <= 1e-4,
    }
    report = {'auditKind': 'saved-STEP-independent-geometry-D1-D2-protected-volume-v1',
              'candidate': candidate_report, 'printedBaseline': base_report, 'beforeRepair': old_report,
              'protectedRegionBidirectionalBooleanComparison': comparison,
              'protectedRegionVsArchivedOldBidirectionalBooleanComparison': old_comparison,
              'wholeBodyBaselineContainment': containment,
              'gates': gates, 'allGatesPass': all(gates.values()),
              'sampling': {'physicalPolarAngleMeridiansPerPatch': 81, 'vSamplesPerMeridian': 161, 'endpointUSamplesPerPatch': 97, 'samplesPerSharedEdge': 25},
              'continuityMeaning': 'The four positive-weight rational Bezier patches have C-infinity interiors. Their saved-STEP joins meet the stated numerical G2 tolerances in a common physical tangent frame. This does not assert a single global C2 parameterization across patch boundaries.',
              'derivativeMeaning': 'Radial derivatives solve the actual STEP map (u,v)->(theta,z) and hold physical theta constant. Parameter isocurve angular drift is reported separately.',
              'limitations': ['Point sampling is numerical evidence together with exact Bezier degrees/knots; it is not a proof over every real-valued point.',
                              'The accepted modification deliberately ends at Z7.4 before the four upper recesses; it does not preserve the old external bulge volume or diameter.',
                              'No rendering normals, mesh smoothing, generator imports, or deleted candidate reports are used as geometric evidence.']}
    (out / f'{args.stem}.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n')
    make_plot(old, candidate, out / f'{args.stem}_meridians.png')
    print(json.dumps({'allGatesPass': report['allGatesPass'], 'gates': gates,
                      'protection': comparison, 'candidateSha256': candidate_report['sha256'],
                      'seamMaxNormalDeg': max(x['maxNormalJumpDeg'] for x in skin_seams),
                      'seamMaxCurvatureJumpPerMm': max(x['maxPrincipalCurvatureJumpPerMm'] for x in skin_seams),
                      'seamMaxSecondFormJumpPerMm': max(x['maxSecondFundamentalFormJumpPerMm'] for x in skin_seams),
                      'report': str(out / f'{args.stem}.json')}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    main()
