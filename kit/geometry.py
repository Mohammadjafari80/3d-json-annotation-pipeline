"""Perspective projection and rasterization for scene-plan camera coordinates."""
import math
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

NEAR = 0.01
SIGNS = np.array([[1 if i & j else -1 for j in (1, 2, 4)] for i in range(8)])
EDGES = [(i, i | j) for i in range(8) for j in (1, 2, 4) if not i & j]

def vector(a, n, field):
    if not isinstance(a, (list, tuple)) or len(a) != n or any(type(x) not in (int,float) or not math.isfinite(x) for x in a):
        raise ValueError(f"{field} needs {n} finite numbers")
    return np.array(a, dtype=float)

def rot(axis, angle):
    c, s = math.cos(math.radians(angle)), math.sin(math.radians(angle))
    a, b = (axis+1)%3, (axis+2)%3
    r = np.eye(3)
    r[a,a] = r[b,b] = c
    r[a,b], r[b,a] = -s, s
    return r

def clip(a, b, w, h):
    # Clip in the image before passing any large projected values to Pillow.
    u, v = 0., 1.
    for x, dx, bound in zip(a, b-a, [w,h]):
        if abs(dx)<1e-12:
            if x<0 or x>bound: return None
        else:
            i,j = sorted((-x/dx, (bound-x)/dx))
            u,v = max(i,u),min(j,v)
            if u>v: return None
    return a+u*(b-a),a+v*(b-a)

def iou(a,b):
    if a is None or b is None: return None
    a,b=np.asarray(a),np.asarray(b)
    inter=np.prod(np.maximum(0,np.minimum(a[2:],b[2:])-np.maximum(a[:2],b[:2])))
    union=np.prod(a[2:]-a[:2])+np.prod(b[2:]-b[:2])-inter
    return round(float(inter/union),4) if union else 0.

class Camera:
    def __init__(self, data, width):
        dims=vector([data['image']['width'],data['image']['height']],2,'image size')
        if min(dims)<=0: raise ValueError('Image dimensions must be positive')
        self.w,self.h=width,max(1,round(width*dims[1]/dims[0]))
        self.size=(self.w,self.h)
        self.scale=np.array(self.size)/1000
        c=data['camera']
        pitch,roll,f=vector([c['pitch_down_deg'],0 if c['roll_deg'] is None else c['roll_deg'],c['focal_px']],3,'camera angles and focal length')
        if f<=0 or abs(pitch)>90: raise ValueError('Invalid focal length or pitch')
        self.pose=rot(2,roll)@rot(0,pitch)
        self.f=f*width/dims[0]
        self.height=None if c.get('position_m') is None else vector(c['position_m'],3,'position_m')[2]
        if self.height is not None and self.height<=0: raise ValueError('Ground reference must be below camera')

    def project(self, a, b):
        if max(a[2],b[2])<NEAR: return None
        if a[2]<NEAR: a=a+(b-a)*(NEAR-a[2])/(b[2]-a[2])
        if b[2]<NEAR: b=b+(a-b)*(NEAR-b[2])/(a[2]-b[2])
        p=np.array([a,b])
        return p[:,:2]*self.f/p[:,2:]+self.scale*500

    def box(self,o):
        part=o.get('visible_trunk') or o.get('segment') or o
        if part.get('center_m') is None and part.get('size_m') is None: return None
        center=vector(part['center_m'],3,'center_m')
        half=vector(part['size_m'],3,'size_m')/2
        if min(half)<=0: raise ValueError('Size must be positive')
        if 'axes_camera' in part:
            axes=np.array([vector(v,3,'axes_camera') for v in part['axes_camera']])
            if axes.shape!=(3,3) or not np.allclose(axes@axes.T,np.eye(3),atol=.003):
                raise ValueError('axes_camera must be orthonormal')
        else:
            yaw,pitch,roll=vector(part.get('rotation_deg',[part.get('heading_deg') or 0,0,0]),3,'rotation_deg')
            m=self.pose@rot(1,-yaw)@rot(0,pitch)@rot(2,roll)
            axes=np.array([m[:,0],m[:,2],-m[:,1]])
        corners=center+(SIGNS*half)@axes
        lines=[self.project(corners[i],corners[j]) for i,j in EDGES]
        lines=[e for e in lines if e is not None]
        if not lines: raise ValueError('Entire box behind near plane')
        points=np.vstack(lines)/self.scale
        bounds=np.r_[points.min(0),points.max(0)]
        return dict(center=center,half=half,axes=axes,corners=corners,lines=lines,
                    bounds=bounds,near=bool(min(corners[:,2])<NEAR))

    def wire(self, draw, box, color, thickness):
        for a,b in box['lines']:
            line=clip(a,b,self.w-1,self.h-1)
            if line: draw.line([tuple(p) for p in line],fill=color,width=thickness)

    def grid(self, draw, color):
        if self.height is None: raise ValueError('Grid needs camera.position_m')
        for x in range(-20,21):
            for a,b in [((x,-20),(x,20)),((-20,x),(20,x))]:
                line=self.project(*[self.pose@np.array([i,1,j])*self.height for i,j in [a,b]])
                if line is not None:
                    ends=clip(*line,self.w-1,self.h-1)
                    if ends: draw.line([tuple(v) for v in ends],fill=color,width=1)

    def solid(self, items, with_depth=False):
        # Pixel rays intersect each local box slab. Keep the nearest surface
        # for each pixel, including intersecting and near-plane-crossing boxes.
        depth=np.full((self.h,self.w),np.inf)
        labels=np.zeros_like(depth,dtype=np.int32)
        faces=np.zeros_like(labels)
        for idx,item in enumerate(items,1):
            box=item['geo']
            lo=np.floor(np.clip(box['bounds'][:2],0,1000)*self.scale).astype(int)
            hi=np.ceil(np.clip(box['bounds'][2:],0,1000)*self.scale).astype(int)
            x0,y0=lo; x1,y1=hi
            if x1<=x0 or y1<=y0: continue
            for top in range(y0,y1,128):
                sl=np.s_[top:min(top+128,y1),x0:x1]
                y,x=np.ogrid[sl]
                x=(x+.5-self.w/2)/self.f
                y=(y+.5-self.h/2)/self.f
                enter=np.full(depth[sl].shape,-np.inf)
                leave=-enter
                face=np.zeros_like(enter,dtype=np.int32)
                for j,(axis,radius) in enumerate(zip(box['axes'],box['half'])):
                    ray=x*axis[0]+y*axis[1]+axis[2]
                    ray=np.where(abs(ray)<1e-12,1e-12,ray)
                    origin=axis@box['center']
                    a,b=(origin-radius)/ray,(origin+radius)/ray
                    near=np.minimum(a,b)
                    face[near>enter]=j+1
                    enter=np.maximum(enter,near)
                    leave=np.minimum(leave,np.maximum(a,b))
                inside=enter<NEAR
                z=np.where(inside,leave,enter)
                hit=(leave>=np.maximum(enter,NEAR)) & (z<depth[sl])
                depth[sl][hit]=z[hit]
                labels[sl][hit]=idx
                faces[sl][hit]=idx*4+face[hit]
        return (labels,faces,depth) if with_depth else (labels,faces)

    def edges_with_depth(self,box):
        for i,j in EDGES:
            a,b=box['corners'][[i,j]]
            seg=self.project(a,b)
            if seg is None: continue
            ends=clip(*seg,self.w-1,self.h-1)
            if not ends: continue
            delta=seg[1]-seg[0]
            d2=delta@delta
            # Inverse z interpolates linearly along a perspective-projected edge.
            z=np.maximum([a[2],b[2]],NEAR)
            inv=[]
            for p in ends:
                t=np.clip(((p-seg[0])@delta)/d2,0,1) if d2>1e-12 else 0
                inv.append((1-t)/z[0]+t/z[1])
            yield ends,np.array(inv)

    def coloured_wires(self,layer,items,thick,shading):
        rgb=np.array(layer)
        depths=np.full((self.h,self.w),np.inf)
        for it in items:
            for (a,b),inv in self.edges_with_depth(it['geo']):
                v=b-a
                # Draw each strip with its own edge-depth test. Interior stays transparent.
                steps=max(1,int(np.ceil(np.max(abs(v))*1.6)))
                t=np.linspace(0,1,steps+1)
                points=a+t[:,None]*v
                z=1/(inv[0]*(1-t)+inv[1]*t)
                shades=tint(it,z,shading)
                for dx in range(-(thick//2),thick//2+1):
                    for dy in range(-(thick//2),thick//2+1):
                        x,y=np.rint(points+[dx,dy]).astype(int).T
                        mask=(x>=0)&(x<self.w)&(y>=0)&(y<self.h)
                        x,y,zz,cc=x[mask],y[mask],z[mask],shades[mask]
                        np.minimum.at(depths,(y,x),zz)
                        hit=depths[y,x]==zz
                        rgb[y[hit],x[hit],:3]=cc[hit]
                        rgb[y[hit],x[hit],3]=255
        return Image.fromarray(rgb)

    def render(self,items,mode,grid=False,shading=True,mono=False):
        layer=Image.new('RGBA',self.size)
        draw=ImageDraw.Draw(layer)
        ink='#19212B'
        thick=max(1,round(self.w/360))
        if grid and mode in 'FH': self.grid(draw,'#C9D0D6')
        if mode=='F' and not mono:
            return self.coloured_wires(layer,items,thick,shading)
        if mode=='H':
            labels,faces,z=self.solid(items,with_depth=True)
            rgb=np.array(layer)
            border=np.zeros_like(labels,dtype=bool)
            border[1:] |= faces[1:]!=faces[:-1]
            border[:,1:] |= faces[:,1:]!=faces[:,:-1]
            border=np.asarray(Image.fromarray(border.astype(np.uint8)).filter(ImageFilter.MaxFilter(2*(thick//2)+1)))>0
            rgb[border]=[25,33,43,255]
            for i,it in enumerate(items,1):
                mask=(labels==i)&~border
                it['H_pixels']=int(mask.sum())
                rgb[mask,:3]=tint(it,z[mask],shading)
                rgb[mask,3]=255
            return Image.fromarray(rgb)
        for it in sorted(items,key=lambda v:-v['geo']['center'][2]):
            if mode=='F': self.wire(draw,it['geo'],ink,thick)
            else:
                rect=np.clip(it['rect'],0,1000)*np.tile(self.scale,2)
                rect=np.minimum(rect,np.tile(np.array(self.size)-1,2))
                outline=it['color'] if mode=='E' and not mono else ink
                draw.rectangle(tuple(rect),outline=outline,width=thick,fill=it['color'] if mode=='G' else None)
        return layer

def tint(item,z,shading):
    """Retain the binding hue while varying the white component with depth."""
    base=np.array(list(bytes.fromhex(item['color'][1:])),dtype=float)
    if not shading: return np.broadcast_to(base.astype('uint8'),(len(z),3))
    bounds=item['geo']['corners'][:,2]
    a,b=item.get('local_limits',(max(NEAR,bounds.min()),bounds.max()))
    lo,hi=item.get('z_limits',(a,b))
    u=np.clip(np.log(z/lo)/max(np.log(hi/lo),1e-8),0,1)
    v=np.clip((z-a)/max(b-a,1e-8),0,1)
    # Local contrast makes the direction of receding edges legible at landscape scales.
    fade=(.42*u+.20*v)[:,None]
    return np.rint(base+(255-base)*fade).astype('uint8')