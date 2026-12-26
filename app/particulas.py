"""Geometria e animação do Uni. Cada linha do estado é sempre a mesma partícula."""
from math import sin, pi, exp
import numpy as np
from aparencia import Appearance, DEFAULT_APPEARANCE, DEFAULT_COUNT, MAX_COUNT

TAU = 2 * pi
SKY = ("#FFFBE2", "#FFF2B4", "#FFAB83", "#FF87D2", "#B285FF", "#7374FF", "#357EFF", "#23C8FF", "#9BFAFF")
PALETTES = {
    "galaxia": SKY,
    "esfera": ("#ADDFFB","#24C8ED","#746FFF","#CEA5FF"),
    "atomo": ("#74FBF2","#37A2F3","#CF8CFF","#FFEBA4"),
    "coracao": ("#FF3354","#FF4788","#FFA9C5"),
    "estrela": ("#FF7C3B","#FFD056","#FFF6C7"),
    "sorriso": ("#FFA439","#FFE363","#FFF4AF"),
    "risada": ("#FC773B","#FFC345","#FFF1BB"),
    "piscada": ("#FF6274","#FFBA54","#FFF0C7"),
    "triste": ("#6676FF","#439DFF","#9AE8FF"),
    "preocupado": ("#6571E9","#B599ED","#FFCBE3"),
    "surpresa": ("#FF6856","#FFC065","#FFEFC4"),
    "raiva": ("#FA275F","#FF6533","#FFC354"),
    "calma": ("#2BBAA6","#81FAE6","#D8FFF4"),
    "neutro": ("#7D89BC","#9FC5E6","#DCE6FF"),
    "ideia": ("#FFA336","#FFD357","#FFFADE"),
    "positivo": ("#08BF93","#62FFD2","#CCFFEF"),
    "duvida": ("#7661F3","#C97AFF","#F6CBFF"),
    "flor": ("#FFE884","#FF609F","#9C6AFF"),
    "infinito": ("#3DFBCE","#5C80FF","#E280FC"),
    "explosao": ("#FFE4AF","#FF7841","#E3519D","#9A70FF"),
}
BASE = ("#5DF5CC", "#56CEFF", "#9390FE", "#E0B2FF")

# As formas de atividade pertencem ao aplicativo e duram enquanto a ação durar.
# Não dependem da resposta do modelo e não são escolhas permanentes.
ACTIVITY = {
    "idle": DEFAULT_APPEARANCE,
    "listen": DEFAULT_APPEARANCE,
    "record": Appearance("escuta", ("#7D86FF","#29CEFF","#6EFFDB","#5FDCFF","#8870FF")),
    "review": Appearance("infinito", ("#FF9458", "#FFEFA3", "#FFB93B"), pulse=.32),
    "calibrate": Appearance("calibracao", ("#FF9A35", "#FFE5AD", "#63E5EF", "#F6FFFF"), speed=.86),
    "think": Appearance("atomo", ("#8178FF", "#CCA0FF", "#91C4FF", "#FFF1D0"), speed=.82),
    "speak": Appearance("esfera", ("#8A78FF", "#23BBFF", "#64F5EB", "#D5FEFF"), speed=1.35),
}
TEXT_REPLY = Appearance("esfera", ("#B9A4FF", "#649DFF", "#65EFE0"), duration=2, pulse=.72)

def _palette(values, stops):
    rgb = np.array([[int(h[i:i+2],16) for i in (1,3,5)] for h in values], dtype=float)
    if len(values) == 1:
        return np.broadcast_to(rgb[0], (len(stops),3)).copy()
    f = np.clip(stops,0,1) * (len(values)-1)
    lo = np.minimum(f.astype(int), len(values)-2)
    return rgb[lo] + (rgb[lo+1]-rgb[lo]) * (f-lo)[:,None]

def _turn(x,y,angle):
    c,s = np.cos(angle),np.sin(angle)
    return c*x - s*y, s*x + c*y

def _path(vertices, u):
    """Reamostragem por comprimento do traço, sem exigir um ponto por partícula."""
    v = np.asarray(vertices, dtype=float)
    v = v[np.r_[True, np.any(np.diff(v[:,:2],axis=0)!=0,axis=1)]]
    d = np.r_[0, np.cumsum(np.hypot(*np.diff(v[:,:2],axis=0).T))]
    return tuple(np.interp(u*d[-1],d,c) for c in v.T)

FACES = {"sorriso","piscada","risada","surpresa","raiva","triste","preocupado","calma","neutro"}

def _icon(name, m):
    """Curvas independentes. Não traçar linhas ligando boca, olhos e contorno."""
    parts = []
    def oval(cx,cy,w,h):
        t=np.linspace(0, TAU, 95)
        return np.column_stack((cx+w*np.cos(t),cy+h*np.sin(t)))
    def arc(cx,cy,w,h):
        t=np.linspace(-1,1,52)
        return np.column_stack((cx+w*t,cy+h*(1.-t*t)))
    if name in FACES:
        parts.append(oval(0,0,.765,.765))
        for side in (-1,1):
            x=side*.275
            if name=="risada" or (name=="piscada" and side==1):
                parts.append(arc(x,-.106,.123,-.118))
            elif name=="calma":
                parts.append(arc(x,-.207,.129,.084))
            else:
                parts.append(oval(x,-.156,.046,.092))
            if name in ("raiva","preocupado","surpresa","triste"):
                dy=.10 if name=="raiva" else -.078
                parts.append([(side*.16,-.326+dy/2),(side*.382,-.326-dy/2)])
        if name=="surpresa":
            parts.append(oval(.0,.27,.147,.176))
        elif name=="risada":
            parts.extend([arc(0,.16,.367,.28), [(-.367,.16),(.367,.16)]])
        elif name in ("triste","raiva","preocupado"):
            parts.append(arc(0,.411,.285,-.158))
            if name=="triste":
                parts.append([(.415,-.029),(.35,.122),(.36,.182),(.42,.222),(.477,.182),(.486,.122),(.415,-.029)])
        elif name=="neutro":
            parts.append([(-.26,.25),(.26,.25)])
        else:
            parts.append(arc(0,.153,.368,.24 if name!="calma" else .131))
    elif name=="duvida":
        t=np.linspace(-pi+.22,.93,128)
        parts.append(np.vstack((np.column_stack((.44*np.cos(t),-.313+.42*np.sin(t))),
                                   [[.086,.133],[.008,.235],[.008,.341]])))
        parts.append(oval(.008,.604,.066,.066))
    elif name=="ideia":
        t=np.linspace(.69,TAU-.69,128)
        parts.append(np.vstack(([[.172,.389],[.207,.236]],
                     np.column_stack((.462*np.sin(t),-.192+.466*np.cos(t))),
                     [[-.207,.236],[-.172,.389],[.172,.389]])))
        parts.extend([[(-.156,.519),(.156,.519)], [(-.105,.65),(.105,.65)],
                      [(-.14,-.089),(0,.039),(.14,-.089)],[(0,.039),(0,.35)]])
        for angle in (-.52,.17,.81,pi-.81,pi-.17,pi+.52):
            parts.append([(r*np.cos(angle),-.192-r*np.sin(angle)) for r in (.636,.787)])
    elif name=="positivo":
        parts.extend([oval(0,0,.77,.77),[(-.42,-.018),(-.11,.291),(.427,-.265)]])
    lengths=np.array([np.hypot(*np.diff(part,axis=0).T).sum() for part in parts])
    ends=np.rint(m*np.cumsum(lengths)/lengths.sum()).astype(int)
    start=0
    sampled=[]
    for part,end in zip(parts,ends):
        if end>start:
            u=(np.arange(end-start)+.5)/(end-start)
            sampled.append(np.stack(_path(part,u),axis=1))
        start=end
    return np.concatenate(sampled).T

class Layout:
    """Calcula destinos em espaço normalizado. O desenho não é dono das partículas."""
    def __init__(self, spec, total):
        self.spec = spec
        m = total
        self.name = name = spec.layout
        rng = np.random.default_rng(3919)
        u = self.u = (np.arange(m)+.5)/m
        idx = np.arange(m)
        a = self.a = TAU*u
        self.noise = rng.uniform(-1,1,(3,m))
        self.phase = rng.random(m)*TAU
        self.base = np.zeros((total,7))
        base = self.base
        # Cada partícula conserva um núcleo luminoso durante as transformações.
        factor = np.clip((720/total)**.28,.66,1.45)
        base[:,2] = (0.82+1.12*rng.random(m)**1.7)*factor
        base[:,3] = .65+.34*rng.random(m)
        colors = spec.palette or PALETTES.get(name,BASE)
        tone = u
        jitter = .024
        self.spin = 0.
        x,y = np.cos(a), np.sin(a)
        if name == "galaxia":
            # Disco inclinado. Cada estrela guarda seu braço, raio, altura e fase.
            dust=np.random.default_rng(125)
            r=np.minimum(.978, u**1.11*.965)
            branch=idx%2
            outer=dust.random(m)<.23
            filament=dust.random(m)<.24
            theta=branch*pi-.45-6.2*np.log1p(2.1*r)
            theta += np.where(filament,.39+.21*np.sin(r*6),0)
            theta += dust.normal(0,.108+.039*r,m)
            theta[outer]=self.phase[outer]
            width=.013+.018*r + .018*outer
            x=r*np.cos(theta)+np.clip(dust.normal(0,1,m),-1.9,1.9)*width
            y=r*np.sin(theta)+np.clip(dust.normal(0,1,m),-1.9,1.9)*width
            self.height=np.clip(dust.normal(0,1,m),-2,2)*(.017+.042*outer+.022*(1-u))
            self.spin=.232
            tone=np.clip(.035+.95*np.power(u,.84)+dust.normal(0,.083,m)
                         +.12*filament-.17*(branch==0)*np.sin(pi*u),0,1)
            giant=dust.random(m)<.083
            base[:,2]=(0.62+1.15*dust.random(m)**2+giant*.82)*(1.-.27*outer)*factor
            base[:,3]=(.66+.33*dust.random(m))*(1-.32*outer)
            jitter=0
        elif name == "coracao":
            t = np.linspace(0,TAU,361)
            x,y = _path(np.c_[.05*16*np.sin(t)**3,
                         -.05*(13*np.cos(t)-5*np.cos(2*t)-2*np.cos(3*t)-np.cos(4*t))-.10],u)
            tone = .5-y*.55
            jitter = .034
        elif name=="estrela":
            t = np.arange(11)*TAU/10 - pi/2
            r = np.where(np.arange(11)%2==1,.405,.878)
            x,y = _path(np.c_[r*np.cos(t), r*np.sin(t)],u)
            tone = np.hypot(x,y)*1.52-.47
        elif name=="flor":
            t = np.linspace(0,TAU,421)
            r = .54+.275*np.cos(6*t)
            x,y = _path(np.c_[r*np.cos(t), r*np.sin(t)],u)
            tone = np.hypot(x,y)
            self.spin = .16
        elif name=="infinito":
            t = np.linspace(0,TAU,361)
            x,y = _path(np.c_[.86*np.sin(t), .45*np.sin(2*t)],u)
            tone = .5+.53*x
        elif name in FACES or name in ("duvida","ideia","positivo"):
            x,y=_icon(name,m)
            tone=.45-y*.56
            jitter=.014 if name in FACES else .021
        elif name=="escuta":
            # Barras de partículas com um centro mais alto e bordas em repouso.
            bars=23
            column=idx%bars
            self.col=column
            x=(column-(bars-1)/2)*.078
            nrows=1+(m-1-column)//bars
            y=2*((idx//bars+.5)/nrows-.5)
            self.band=np.abs(x)/.86
            self.delay=self.band*.77
            tone=.5+.56*x
            base[:,2]*=.90
            jitter=.009
        elif name=="esfera":
            self.lat = 1.-2.*u
            self.rad = np.sqrt(1.-self.lat**2)
            self.long = idx*2.3999632297
            jitter = 0
        elif name=="calibracao":
            self.group = idx%3
            self.ring_angle = TAU*(idx//3+.5)/(1+(m-1-self.group)//3)
            tone = self.group/2
            jitter = 0
        elif name=="atomo":
            self.group = idx%3
            tone = np.where(u<.11,1.,self.group/3)
            self.spin = .14
            jitter = 0
        elif name=="explosao":
            self.ray = (idx%41)*TAU/41 + self.noise[0]*.023
            jitter = 0
        else:
            raise ValueError(f"Expressão desconhecida: {name}")
        base[:,4:7] = _palette(colors,tone)
        base[:,0],base[:,1] = x+jitter*self.noise[0], y+jitter*self.noise[1]

    def targets(self, clock, mic=0., syllable=0.):
        t = clock*self.spec.speed
        result = self.base.copy()
        out = result
        x,y = out[:,0],out[:,1]
        name = self.name
        if name=="escuta":
            env=.24+.76*np.cos(self.band*pi*.5)**1.4
            pattern=.5+.5*np.sin(self.col*2.41-5.6*t+np.sin(3.3*t+self.delay*5))
            strength=.28+.64*mic+.12*syllable
            height=.051+env*(.131+strength*(.33+.49*pattern))
            y *= height
            out[:,3] *= .78+.22*pattern
            out[:,2] *= .9+.25*syllable
        elif name=="esfera":
            lon = self.long+t*.64
            depth = self.rad * np.sin(lon)
            x[:], y[:] = _turn(.765*self.rad*np.cos(lon), .765*self.lat,-.34)
            out[:,2] *= .90+.32*depth
            out[:,3] *= .76+.24*depth
        elif name=="calibracao":
            angle=self.ring_angle + (1-2*(self.group%2))*t*(.85-.17*self.group)
            radius=.30+.25*self.group
            x[:],y[:]=radius*np.cos(angle),radius*np.sin(angle)
            sweep=(.5+.5*np.cos(angle-2.4*t))**5
            out[:,2] *= .78+.62*sweep
            out[:,3] *= .4+.6*sweep
        elif name=="atomo":
            angle = self.a*3 + 1.02*t
            x[:], y[:] = _turn(.856*np.cos(angle), .285*np.sin(angle), self.group*pi/3)
            core = self.u<.11
            r = .13*np.sqrt(self.u[core]/.11)
            x[core],y[core] = r*np.cos(self.phase[core]),r*np.sin(self.phase[core])
            out[:,2] *= 1.+np.sin(angle)*.18
        elif name=="explosao":
            r = .08+(.55+.33*np.sin(1.8*t-.7*self.u))*self.u**.65
            x[:],y[:] = r*np.cos(self.ray),r*np.sin(self.ray)
        elif name=="coracao":
            beat = .045*max(0.,sin(t*4.1))**4
            out[:,:2] *= 1+beat
        if self.spin:
            x[:],y[:] = _turn(x,y,self.spin*t)
        if name=="galaxia":
            depth = y.copy()
            y *= .657
            y += self.height
            x[:],y[:] = _turn(x,y,-.42)
            blink=.5+.5*np.sin(self.phase+t*1.8)
            out[:,2] *= 1.+.16*depth+.15*blink**5
            out[:,3] *= .88+.11*depth+.11*blink
        x += (.003 if name=="escuta" else .008)*np.cos(t*1.17+self.phase)
        y += .009*np.sin(t*1.44+self.phase)
        out[:,2] *= 1.+.09*np.sin(t*1.75+self.phase)
        if self.spec.pulse:
            out[:,:2] *= 1+.049*self.spec.pulse*sin(t*3)
            out[:,2] *= 1+.32*self.spec.pulse*sin(t*3)
        return result

def _match(current, target):
    """Bijeção espacial em O(n log² n), sem uma matriz de distâncias n por n."""
    order = np.empty(len(current), dtype=np.intp)
    def split(left,right,axis):
        left = left[np.argsort(current[left,axis])]
        right = right[np.argsort(target[right,axis])]
        if len(left)<=12:
            order[left] = right
        else:
            mid = len(left)//2
            split(left[:mid],right[:mid],1-axis)
            split(left[mid:],right[mid:],1-axis)
    ids = np.arange(len(current))
    split(ids,ids,0)
    return order

class Swarm:
    """Um único conjunto de posições e velocidades, inclusive em trocas interrompidas."""
    def __init__(self, now, count=DEFAULT_COUNT):
        self.count = max(120,min(int(count),MAX_COUNT))
        self.layout = self.galaxy = Layout(DEFAULT_APPEARANCE,self.count)
        self.order = np.arange(self.count)
        self.data = self.layout.targets(0.)
        self.velocity = np.zeros_like(self.data)
        self.last = now
        self.until = None
        self.activity = "idle"
        self.automatic = True
        self.activity_layouts = {"idle": self.galaxy,"listen":self.galaxy}
        self.galaxy_light=1.
        self.word_time = self.min_record_until = -10.
        self.cues=[]
        self.current_word=""
        self.clock = self.epoch = 0.
        self.phase = np.arange(self.count)*2.39996323
        self.audio = self.mic = self.thinking = self.listen = 0.
        self.speech_shape = self.input_shape = 0.
        self.age = 10.

    @property
    def appearance(self):
        return self.layout.spec

    def _aim(self, layout, automatic):
        self.automatic = automatic
        if layout.spec == self.appearance:
            return
        # Atualizar apenas os destinos. Nem uma interrupção reposiciona as partículas.
        self.epoch = 0. if layout is self.galaxy else self.clock
        self.order = _match(self.data, layout.targets(self.clock-self.epoch))
        self.layout = layout
        self.age = 0.

    def _follow_activity(self):
        state = self.activity
        if state not in self.activity_layouts:
            self.activity_layouts[state] = Layout(ACTIVITY[state], self.count)
        self._aim(self.activity_layouts[state], True)

    def set_activity(self, state, now):
        state = state if state in ACTIVITY else "idle"
        # Em falas curtas a primeira palavra e o fim podem vir no mesmo quadro.
        # Mostrar a escuta brevemente sem atrasar a transcrição ou o envio.
        if (state in ("review", "think") and self.activity == "record"
                and now < self.min_record_until):
            return
        if state != self.activity:
            self.activity = state
            if state in ("record","review","think","calibrate"):
                self.cues.clear()
                self.until = None
            if state!="record":
                self.current_word=""
                self.word_time = self.min_record_until = -10.
        if self.until is not None and now >= self.until:
            if self.cues:
                self._next_expression(now)
            else:
                self.until = None
        if self.until is None and (not self.automatic or self.appearance != ACTIVITY[state]):
            self._follow_activity()

    def heard(self,text,now):
        if self.activity == "record" and text and text != self.current_word:
            if not self.current_word:
                self.min_record_until = now + .52
            self.word_time=now
            self.current_word=text

    def _next_expression(self,now):
        spec=self.cues.pop(0)
        self._aim(Layout(spec,self.count),False)
        self.until=now+(1.63 if self.cues else spec.duration+.43)

    def express(self,expressions,now):
        self.cues=list(expressions)
        if self.cues:
            self._next_expression(now)

    def finish_speech(self, now):
        # Uma fala curtíssima não pode apagar um desenho ainda em formação.
        # Se houver mais expressões na resposta, a fila segue até o último gesto.
        if self.until is not None and not self.cues:
            remaining = max(0., 1.32 - self.age)
            self.until = min(self.until, now + remaining)

    def clear_expression(self):
        self.cues.clear()
        self.until=None
        if not self.automatic:
            self._follow_activity()

    def text_reply(self,now):
        if self.until is None:
            self.express((TEXT_REPLY,),now)

    def advance(self, now, state="idle", voice=0., mic=0.):
        self.set_activity(state,now)
        state = self.activity
        dt = max(0.,min(.085,now-self.last))
        self.last = now
        if dt<=0:
            return
        def follow(prev,value,attack,release):
            return value+(prev-value)*exp(-dt/(attack if value>prev else release))
        self.audio = follow(self.audio, min(1.,max(0.,voice)) if state=="speak" else 0., .024,.112)
        self.mic = follow(self.mic, min(1.,max(0.,mic)) if state=="record" else 0.,.04,.14)
        self.thinking = follow(self.thinking, float(state in ("think","review")), .31,.44)
        self.listen = follow(self.listen, float(state=="record"), .16,.23)
        self.galaxy_light = follow(self.galaxy_light, float(self.layout is self.galaxy), .28,.14)
        self.speech_shape = follow(self.speech_shape, float(self.automatic and state=="speak"), .17,.15)
        self.input_shape = follow(self.input_shape, float(self.automatic and state=="record"), .17,.15)
        self.clock += dt*(1+1.7*self.thinking)
        self.age += dt
        t = self.clock if self.layout is self.galaxy else self.clock-self.epoch
        syllable=exp(-max(0.,now-self.word_time)/.285)
        goal = self.layout.targets(t,self.mic,syllable)[self.order]
        # Solução analítica de uma mola criticamente amortecida. Preserva velocidade
        # e posição ao inverter a direção ou interromper uma transformação.
        # As fases curtas da conversa precisam ser reconhecíveis em menos de 1 s.
        omega = (16.5 if state=="record" else
                 9.4+5.5*min(1.,self.age/.64)**2 if self.automatic
                 else 8.1+6.8*min(1.,self.age/.82)**2)
        decay = exp(-omega*dt)
        diff = self.data-goal
        impulse = (self.velocity+omega*diff)*dt
        self.data[:] = goal + (diff+impulse)*decay
        self.velocity[:] = (self.velocity-omega*impulse)*decay

    def display(self):
        """Transformações globais contínuas, aplicadas também durante a viagem."""
        out = self.data.copy()
        x,y = out[:,0],out[:,1]
        r = np.hypot(x,y)
        time = self.clock
        sound = self.audio
        listen = self.listen
        think = self.thinking
        pulse = (.5+.5*np.sin(r*10-time*3.0))
        out[:,:2] *= (1.-think*(.052+.035*sin(2.*time))+.058*sound+
                       .012*listen*np.cos(8*r-time*2))[:,None]
        if self.speech_shape*sound > .0001:
            # O relevo acompanha o nível medido no áudio que chega aos alto-falantes.
            out[:,:2] *= (1+self.speech_shape*sound*(.115+.065*np.sin(7*y+time*7)))[:,None]
        y *= 1+self.input_shape*self.mic*.46
        y += self.mic*.078*np.sin(6*x+time*4)
        y += .012*sin(.89*time)
        # Preserva a margem da janela mesmo nos picos de áudio.
        np.clip(out[:,:2],-1.094,1.094,out=out[:,:2])
        force = sound*(.72+.28*pulse) + think*.35*pulse + .57*self.mic
        out[:,2] *= 1.+force*.56
        out[:,3] = np.clip(out[:,3] + (1-out[:,3])*.85*force,.045,1.)
        rgb = out[:,4:]
        rgb += ((np.array([103.,246.,212.])-rgb)*(.26*listen) +
                (np.array([190.,123.,255.])-rgb)*(.29*think))
        rgb += (255.-rgb)*(.49*force[:,None])
        np.clip(rgb,0,255,out=rgb)
        return out
