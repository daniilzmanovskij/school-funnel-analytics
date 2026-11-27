# Код написан при помощи ИИ.
"""Planning example, not a calculation from business observations."""
from statistics import NormalDist
from math import sqrt,ceil
import json
def estimate(p_control=.15,p_treatment=.10,alpha=.05,power=.8,reserve=.15):
 mean=(p_control+p_treatment)/2
 z_alpha=NormalDist().inv_cdf(1-alpha/2);z_power=NormalDist().inv_cdf(power)
 n=ceil((z_alpha*sqrt(2*mean*(1-mean))+z_power*sqrt(p_control*(1-p_control)+p_treatment*(1-p_treatment)))**2/(p_control-p_treatment)**2)
 return dict(assumptions_only=True,per_arm=n,recruit_per_arm=ceil(n/(1-reserve)),total=2*ceil(n/(1-reserve)))
if __name__=='__main__':print(json.dumps(estimate()))
