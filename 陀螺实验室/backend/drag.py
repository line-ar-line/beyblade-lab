"""Positive diagonal viscous/quadratic rotational drag in the assembly frame."""
from dataclasses import dataclass
import math

import numpy as np


@dataclass(frozen=True)
class AirDrag:
    axial_linear: float
    transverse_linear: float
    axial_quadratic: float = 0.
    transverse_quadratic: float = 0.

    @classmethod
    def parse(cls,value,legacy_spin_drag):
        value=value or {}
        coefficients=[float(value.get('axialLinear',legacy_spin_drag)),float(value.get('transverseLinear',legacy_spin_drag)),float(value.get('axialQuadratic',0)),float(value.get('transverseQuadratic',0))]
        if not all(math.isfinite(number) and 0<=number<=(100 if index<2 else .1) for index,number in enumerate(coefficients)):
            raise ValueError('空气线性阻尼需0–100 s⁻¹，二次阻尼需0–0.1 rad⁻¹。')
        unknown=set(value)-{'axialLinear','transverseLinear','axialQuadratic','transverseQuadratic'}
        if unknown:
            raise ValueError(f'未知空气阻尼参数 {sorted(unknown)}')
        return cls(*coefficients)

    def damping(self,omega_body,inertia_tensor):
        omega=np.asarray(omega_body,dtype=float)
        reference=float(np.asarray(inertia_tensor)[2,2])
        perpendicular=float(np.hypot(omega[0],omega[1]))
        transverse=self.transverse_linear+self.transverse_quadratic*perpendicular
        axial=self.axial_linear+self.axial_quadratic*abs(float(omega[2]))
        return reference*np.array([transverse,transverse,axial])

    def torque(self,omega_body,inertia_tensor):
        return -self.damping(omega_body,inertia_tensor)*np.asarray(omega_body)

    def to_dict(self):
        return {'axialLinear':self.axial_linear,'transverseLinear':self.transverse_linear,'axialQuadratic':self.axial_quadratic,'transverseQuadratic':self.transverse_quadratic}
