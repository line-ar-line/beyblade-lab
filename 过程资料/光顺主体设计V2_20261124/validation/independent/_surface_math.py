"""Independent saved-B-rep differential mathematics, reused from the P1 audit.
No CAD generator is imported or executed. This module does not write files.
"""
import math
import numpy as np
import cadquery as cq
from OCP.BRep import BRep_Tool
from OCP.BRepAdaptor import BRepAdaptor_Curve, BRepAdaptor_Surface
from OCP.GeomAPI import GeomAPI_ProjectPointOnSurf
from OCP.gp import gp_Pnt, gp_Vec

def face_data(face):
    box = face.BoundingBox()
    return {'kind': face.geomType(), 'areaMm2': face.Area(),
            'zRangeMm': [box.zmin, box.zmax],
            'xyReachMm': max(abs(box.xmin), abs(box.xmax), abs(box.ymin), abs(box.ymax))}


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

