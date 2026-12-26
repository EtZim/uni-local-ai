"""Renderização Qt com atlas de pequenos halos reutilizáveis e subpixel."""
from functools import lru_cache
import numpy as np
from PySide6.QtCore import QRectF, Qt
from PySide6.QtGui import QColor, QImage, QPainter, QRadialGradient

SIDE = 248
SCALE = 103.0
SPRITE = 48
SOURCE = QRectF(0,0,SPRITE,SPRITE)

@lru_cache(maxsize=1024)
def _star(code):
    r,g,b = (min(255,int(c)*12) for c in (code>>10, (code>>5)&31, code&31))
    result = QImage(SPRITE,SPRITE,QImage.Format.Format_ARGB32_Premultiplied)
    result.fill(0)
    p = QPainter(result)
    h = SPRITE/2
    glow = QRadialGradient(h,h,h)
    # Centro brilhante, contorno colorido e halo suave até a borda.
    def tint(light,alpha,scale=1.):
        return QColor(*(min(255,int(scale*(v+(255-v)*light))) for v in (r,g,b)),alpha)
    glow.setColorAt(0.,tint(.84,255))
    glow.setColorAt(.092,tint(.35,255))
    glow.setColorAt(.184,tint(.0,255))
    glow.setColorAt(.222,tint(.0,208,.83))
    glow.setColorAt(.25,tint(.0,78,.78))
    glow.setColorAt(.39,tint(.0,39))
    glow.setColorAt(.64,tint(.0,16))
    glow.setColorAt(1.,tint(.0,0))
    p.fillRect(0,0,SPRITE,SPRITE,glow)
    p.end()
    return result

def paint_swarm(painter, swarm):
    particles = swarm.display()
    # Desenho no espaço lógico do Qt para suportar monitores com DPI diferente.
    particles[:,:2] *= SCALE
    particles[:,:2] += SIDE/2
    widths = np.clip(particles[:,2]*4.25, 2.2, 34.)
    shade = ((particles[:,4:]+6.)/12).astype(np.int32)
    codes = (shade[:,0]<<10) + (shade[:,1]<<5) + shade[:,2]
    painter.setRenderHint(QPainter.RenderHint.SmoothPixmapTransform)
    if swarm.galaxy_light>.012:
        _cloud(painter,particles,swarm.galaxy_light)
    pos = particles[:,:2]-widths[:,None]
    draw = painter.drawImage
    opacity = painter.setOpacity
    for (x,y),w,level,code in zip(pos.tolist(), (2*widths).tolist(), particles[:,3].tolist(), codes.tolist()):
        opacity(level)
        draw(QRectF(x,y,w,w),_star(code),SOURCE)
    opacity(1.)
    if swarm.galaxy_light>.012:
        _rays(painter,particles,swarm.galaxy_light)

@lru_cache(maxsize=96)
def _mist(code):
    r,g,b=(((code>>shift)&7)*36 for shift in (6,3,0))
    im=QImage(64,64,QImage.Format.Format_ARGB32_Premultiplied)
    im.fill(0)
    p=QPainter(im)
    grad=QRadialGradient(32,32,32)
    for stop,alpha in ((0,164),(.27,111),(.52,50),(.8,11),(1,0)):
        grad.setColorAt(stop,QColor(r,g,b,alpha))
    p.fillRect(0,0,64,64,grad)
    p.end()
    return im

@lru_cache(maxsize=1)
def _glint():
    # Difração suave concentrada nas estrelas maiores.
    y,x=np.mgrid[-48:49,-48:49]/48.
    light=np.exp(-np.hypot(x,y)*5.8)
    cross=(np.exp(-np.abs(x)*39-np.abs(y)*3.1)+np.exp(-np.abs(y)*47-np.abs(x)*3.8))
    alpha=np.clip((light+.95*cross)*(1-np.maximum(np.abs(x),np.abs(y))),0.,1.)
    rgba=np.uint8(np.stack([255*alpha,252*alpha,247*alpha,255*alpha],axis=2))
    return QImage(rgba.data,97,97,rgba.strides[0],QImage.Format.Format_RGBA8888_Premultiplied).copy()

def _cloud(painter,particles,amount):
    # As nuvens seguem as estrelas. Nenhum disco opaco é desenhado sobre a área de trabalho.
    center=SIDE*.5
    opacity=painter.setOpacity
    draw=painter.drawImage
    tile=QRectF(0,0,64,64)
    picks=particles[::max(3,len(particles)//165)]
    for x,y,r,a,red,green,blue in picks.tolist():
        d=14.+r*4.
        code=int(red/36.5)*64+int(green/36.5)*8+int(blue/36.5)
        opacity(amount*a*.275)
        draw(QRectF(x-d,y-d,d*2,d*2),_mist(code),tile)
    for radius,color,opacity_at_core in ((52,0o723,.72),(30,0o744,.94),(16,0o765,1.)):
        opacity(amount*opacity_at_core)
        draw(QRectF(center-radius,center-radius,2*radius,2*radius),_mist(color),tile)

def _rays(painter,particles,amount):
    star=_glint()
    source=QRectF(0,0,97,97)
    for x,y,r,a in particles[particles[:,2]>2.02,:4].tolist():
        radius=5.1*r
        painter.setOpacity(min(1.,amount*a*(r-2.)*1.3))
        painter.drawImage(QRectF(x-radius,y-radius,2*radius,2*radius),star,source)
    center=SIDE*.5
    painter.setOpacity(amount*.94)
    painter.drawImage(QRectF(center-32,center-32,64,64),star,source)
    painter.setOpacity(1.)
