"""Explicit accuracy settings; multiCCD is a contact manifold, not swept CCD."""
from dataclasses import dataclass
import math


@dataclass(frozen=True)
class SimulationPrecision:
    preset: str = 'preview'
    base_timestep: float = 1/12000
    max_angle_degrees: float = 3.
    contact_scale_mm: float = 1.2
    integrator: str = 'RK4'
    multi_ccd: bool = False
    native_ccd: bool = True

    @classmethod
    def parse(cls,value=None):
        value=value or {}
        preset=value.get('preset','preview')
        if preset not in ('preview','study'):
            raise ValueError('simulationPrecision.preset 必须为 preview 或 study。')
        base=float(value.get('baseTimestep',1/12000))
        angle=float(value.get('maxAngleStepDegrees',1. if preset=='study' else 3.))
        scale=float(value.get('minContactScaleMm',1.2))
        integrator=value.get('integrator','RK4')
        if integrator not in ('implicitfast','RK4'):
            raise ValueError('simulationPrecision.integrator 必须为 implicitfast 或 RK4。')
        multi_ccd=value.get('multiCCD',False)
        if not isinstance(multi_ccd,bool):
            raise ValueError('simulationPrecision.multiCCD 必须为布尔值。')
        native_ccd=value.get('nativeCCD',True)
        if not isinstance(native_ccd,bool):
            raise ValueError('simulationPrecision.nativeCCD 必须为布尔值。')
        if not 1/240000<=base<=1/2000 or not .1<=angle<=6 or not .05<=scale<=10:
            raise ValueError('原生求解精度参数越界。')
        return cls(preset,base,angle,scale,integrator,multi_ccd,native_ccd)

    @property
    def max_angle(self):
        return math.radians(self.max_angle_degrees)

    def to_dict(self):
        return {'preset':self.preset,'baseTimestep':self.base_timestep,'maxAngleStepDegrees':self.max_angle_degrees,'minContactScaleMm':self.contact_scale_mm,'integrator':self.integrator,'multiCCD':self.multi_ccd,'nativeCCD':self.native_ccd}
