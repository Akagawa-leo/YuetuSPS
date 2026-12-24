"""Linear elastic free annulus, plane strain. SI units, tension positive."""
import os
os.environ['OPENBLAS_NUM_THREADS']='1'
import numpy as np, scipy.sparse as sp
from scipy.sparse.linalg import splu
import time,json
from pathlib import Path
P=Path(__file__).resolve().parent
a,b,E,nu=3.,3.3,30e9,.2
D=E/((1+nu)*(1-2*nu))*np.array([[1-nu,nu,0],[nu,1-nu,0],[0,0,(1-2*nu)/2]])
def model(n, nr):
 t=time.perf_counter()
 th=np.arange(n)*2*np.pi/n; r=np.linspace(a,b,nr+1)
 xy=(r[:,None,None]*np.stack([np.cos(th),np.sin(th)],axis=1)).reshape(-1,2)
 i=np.arange(nr*n);j=i//n*n+(i+1)%n
 tri=np.concatenate([np.stack([i,i+n,j+n],1),np.stack([i,j+n,j],1)])
 x=xy[tri]; J=x[:,1:]-x[:,0,None]; area=np.linalg.det(J)/2
 assert min(area)>0
 gx=np.stack([x[:,1,1]-x[:,2,1],x[:,2,1]-x[:,0,1],x[:,0,1]-x[:,1,1]],1)/(2*area[:,None])
 gy=np.stack([x[:,2,0]-x[:,1,0],x[:,0,0]-x[:,2,0],x[:,1,0]-x[:,0,0]],1)/(2*area[:,None])
 B=np.zeros((len(tri),3,6)); B[:,0,::2]=gx;B[:,1,1::2]=gy;B[:,2,::2]=gy;B[:,2,1::2]=gx
 k=(B.transpose(0,2,1)@D@B)*area[:,None,None]
 dof=(tri[:,:,None]*2+np.arange(2)).reshape(-1,6)
 K=sp.coo_matrix((k.ravel(),(np.broadcast_to(dof[:,:,None],k.shape).ravel(),np.broadcast_to(dof[:,None,:],k.shape).ravel())),shape=(2*len(xy),)*2).tocsc()
 # remove two translations and rotation at diametrically opposite nodes
 free=np.ones(2*len(xy),bool);free[[0,1,n+1]]=False
 F=np.zeros((2*len(xy),3))
 u=nr*n+np.arange(n);v=nr*n+(np.arange(n)+1)%n
 mid=(xy[u]+xy[v])/2; theta=np.arctan2(mid[:,1],mid[:,0])
 # chord outward normal, edge length; 1 MPa basis tractions
 traction=-mid/np.linalg.norm(mid,axis=1)[:,None]*np.linalg.norm(xy[v]-xy[u],axis=1)[:,None]*.5*1e6
 modes=np.stack([np.ones(n),np.cos(2*theta),np.sin(2*theta)],1)
 for q in (u,v):
  for d in range(2):np.add.at(F,2*q+d,traction[:,d,None]*modes)
 def profile(sol):
  stress=(D@B@sol[dof])/1e6
  acc=np.zeros((len(xy),3,sol.shape[1]));weight=np.zeros(len(xy))
  for q in tri.T:
   np.add.at(acc,q,stress*area[:,None,None]);np.add.at(weight,q,area)
  s=acc[:n]/weight[:n,None,None]
  hoop=s[:,0]*np.sin(th)[:,None]**2+s[:,1]*np.cos(th)[:,None]**2-2*s[:,2]*np.sin(th)[:,None]*np.cos(th)[:,None]
  axial=nu*(s[:,0]+s[:,1])
  return np.stack([hoop,axial],1)
 fac0=splu(K[free][:,free].tocsc())
 def solve(coeff,reuse=False):
  sol=np.zeros((len(free),coeff.shape[1]));fac=fac0 if reuse else splu(K[free][:,free].tocsc());sol[free]=fac.solve((F@coeff)[free]);return profile(sol)
 basis=solve(np.eye(3),True);setup=time.perf_counter()-t
 return basis,solve,setup
def run():
 basis,solve,setup=model(384,16)
 fine,_,fine_setup=model(768,32)
 lam=-2*b*b/(b*b-a*a)
 theta=np.arange(384)*2*np.pi/384
 rng=np.random.default_rng(19)
 err=[];err_fem=[];cons=[];fem_time=[];cache_time=[];analytic_time=[];reused_time=[]
 cases=[(m,k,phi) for m,k,phi in zip(rng.uniform(.01,.07,20),rng.uniform(0,.8,20),rng.uniform(0,np.pi,20))]
 for m,k,phi in cases:
  c=np.array([m,m*k*np.cos(2*phi),m*k*np.sin(2*phi)])
  t=time.perf_counter();ref=fine[::2]@c;t=time.perf_counter()
  ana=np.tile([m*lam,m*lam*nu],(384,1));analytic_time.append(time.perf_counter()-t)
  t=time.perf_counter();live=solve(c[:,None])[:,:,0];fem_time.append(time.perf_counter()-t)
  t=time.perf_counter();reuse=solve(c[:,None],True)[:,:,0];reused_time.append(time.perf_counter()-t);assert np.max(np.abs(reuse-live))<1e-9
  t=time.perf_counter();pred=basis@c;cache_time.append(time.perf_counter()-t)
  err.append(np.linalg.norm(ana-ref)/np.linalg.norm(ref));err_fem.append(np.linalg.norm(pred-ref)/np.linalg.norm(ref));cons.append(np.max(np.abs(pred-live)))
 uniform=np.linalg.norm(basis[:,0,0]-lam)/(np.sqrt(384)*abs(lam))
 report=dict(mesh=[384,16],reference=[768,32],cases=len(cases),uniform_Lame_relative_error=uniform,mean_relative_error_analytic=np.mean(err),mean_relative_error_fem=np.mean(err_fem),max_relative_error_fem=max(err_fem),cache_vs_direct_max_abs_MPa=max(cons),median_ms_analytic=1000*np.median(analytic_time),median_ms_fem_reusing_assembly=1000*np.median(fem_time),median_ms_fem_reusing_factor=1000*np.median(reused_time),median_ms_cached=1000*np.median(cache_time),precompute_s=setup,fine_s=fine_setup)
 (P/'benchmark.json').write_text(json.dumps(report,indent=2))
 (P/'stress_basis.js').write_text('const STRESS_BASIS='+json.dumps(basis.round(8).tolist(),separators=(',',':'))+';')
 print(json.dumps(report,indent=2))
 print('Example ranges', (basis@np.array([.5,.4,0]))[:,0].min(),(basis@np.array([.5,.4,0]))[:,0].max())
if __name__=='__main__':run()
