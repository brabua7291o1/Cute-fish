import array
import math
import os
import random
import tempfile
import time
import wave

from kivy.app import App
from kivy.clock import Clock
from kivy.graphics import Color, Ellipse, Triangle, Rectangle, Line
from kivy.uix.label import Label
from kivy.uix.widget import Widget

try:
    from plyer import accelerometer
except Exception:
    accelerometer = None

# ----------------------------- настройки -----------------------------
GRAVITY = 9.8
SHAKE_DELTA = 3.0      # отклонение от покоя, м/с² (меньше = чувствительнее)
JERK_DELTA = 2.0       # резкий скачок между замерами (ловит хлопки по корпусу)
COOLDOWN = 0.7         # пауза между кормлениями, сек
FISH_COUNT = 16
SHRIMP_COUNT = 6
MAX_CARRIERS = 4       # сколько рыбок одновременно несут корм креветкам
MAX_FOOD = 60
MAX_HEARTS = 30
FPS = 30
VOLUME = 0.8           # громкость звуков 0..1

# масштаб под размер экрана (считается при старте)
SC = 1.0
FLOOR = 34.0           # высота песочка

# (тело, пузико, плавники)
PALETTES = [
    ((1.00, 0.70, 0.78), (1.00, 0.88, 0.92), (1.00, 0.55, 0.68)),
    ((1.00, 0.80, 0.45), (1.00, 0.93, 0.72), (1.00, 0.65, 0.30)),
    ((0.70, 0.88, 1.00), (0.88, 0.96, 1.00), (0.45, 0.75, 1.00)),
    ((0.78, 0.72, 1.00), (0.90, 0.88, 1.00), (0.62, 0.55, 1.00)),
    ((0.70, 1.00, 0.80), (0.88, 1.00, 0.92), (0.45, 0.90, 0.65)),
    ((1.00, 0.95, 0.55), (1.00, 0.99, 0.80), (1.00, 0.85, 0.30)),
]


# =====================================================================
#  ЗВУКИ (генерируются кодом, никаких файлов не нужно)
# =====================================================================
RATE = 22050


def tone(f0, f1, dur, decay):
    n = int(RATE * dur)
    out, phase = [], 0.0
    for i in range(n):
        t = i / RATE
        f = f0 + (f1 - f0) * (t / dur)
        phase += 2 * math.pi * f / RATE
        env = math.exp(-t * decay) * min(1.0, i / (RATE * 0.004))
        out.append(math.sin(phase) * env)
    return out


def silence(dur):
    return [0.0] * int(RATE * dur)


def noise(dur, decay):
    out, last = [], 0.0
    for i in range(int(RATE * dur)):
        last += (random.uniform(-1, 1) - last) * 0.3      # простой фильтр
        out.append(last * math.exp(-(i / RATE) * decay) * 1.6)
    return out


def make_bloop(f):
    return tone(f, f * 1.9, 0.14, 22)


def make_nom(p):
    return tone(330 * p, 250 * p, 0.06, 30) + silence(0.03) + tone(300 * p, 220 * p, 0.07, 30)


def make_chirp(p):
    return (tone(660 * p, 660 * p, 0.07, 18) + tone(880 * p, 880 * p, 0.07, 18)
            + tone(1175 * p, 1175 * p, 0.12, 14))


def make_click(p):
    return tone(1900 * p, 1700 * p, 0.02, 120) + silence(0.03) + tone(2200 * p, 2000 * p, 0.02, 120)


def save_wav(path, samples):
    data = array.array("h", [int(max(-1.0, min(1.0, s)) * 32767 * 0.55) for s in samples])
    with wave.open(path, "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(RATE)
        wf.writeframes(data.tobytes())


class Sounds:
    def __init__(self):
        self.pools = {}
        self.idx = {}
        self.last = {}
        try:
            from kivy.core.audio import SoundLoader
            folder = tempfile.mkdtemp(prefix="fish_snd_")
            sets = {
                "bloop": [make_bloop(f) for f in (380, 450, 530, 620)],
                "nom": [make_nom(p) for p in (1.0, 1.15, 0.88)],
                "chirp": [make_chirp(p) for p in (1.0, 1.25)],
                "click": [make_click(p) for p in (1.0, 1.2)],
                "splash": [noise(0.18, 14)],
            }
            for kind, variants in sets.items():
                pool = []
                for i, samples in enumerate(variants):
                    path = os.path.join(folder, f"{kind}{i}.wav")
                    save_wav(path, samples)
                    snd = SoundLoader.load(path)
                    if snd:
                        pool.append(snd)
                self.pools[kind] = pool
        except Exception as e:
            print("Звук не запустился:", e)

    def play(self, kind, volume=1.0, gap=0.08):
        pool = self.pools.get(kind)
        if not pool:
            return
        now = time.time()
        if now - self.last.get(kind, 0) < gap:
            return
        self.last[kind] = now
        i = self.idx.get(kind, 0) % len(pool)
        self.idx[kind] = i + 1
        try:
            snd = pool[i]
            snd.volume = volume * VOLUME
            snd.stop()
            snd.play()
        except Exception:
            pass


# =====================================================================
#  РЫБКА
# =====================================================================
class Fish:
    def __init__(self, w, h):
        self.x = random.uniform(50 * SC, w - 50 * SC)
        self.y = random.uniform(h * 0.25, h - 80 * SC)
        self.size = random.uniform(14, 30) * SC
        self.speed = random.uniform(30, 70) * SC
        self.body, self.belly, self.fin = random.choice(PALETTES)
        self.tx, self.ty = self.x, self.y
        self.dir = random.choice([-1, 1])
        self.phase = random.uniform(0, 6.28)
        self.hungry = False
        self.carry = None
        self.carry_time = 0

    def update(self, dt, w, h, water_food):
        self.phase += dt * 9
        self.hungry = False
        if self.carry:
            sh = self.carry
            self.tx, self.ty = sh.x, FLOOR + sh.size * 2.4
            speed = self.speed * 2.2
            self.carry_time += dt
        elif water_food:
            target = min(water_food, key=lambda f: (f[0] - self.x) ** 2 + (f[1] - self.y) ** 2)
            self.tx, self.ty = target[0], target[1]
            speed = self.speed * 2.8
            self.hungry = True
        else:
            speed = self.speed
            if (self.tx - self.x) ** 2 + (self.ty - self.y) ** 2 < (12 * SC) ** 2:
                self.tx = random.uniform(50 * SC, w - 50 * SC)
                self.ty = random.uniform(h * 0.2, h - 80 * SC)

        dx, dy = self.tx - self.x, self.ty - self.y
        dist = math.hypot(dx, dy)
        if dist > 1:
            step = min(speed * dt, dist)
            self.x += dx / dist * step
            self.y += dy / dist * step
        if abs(dx) > 3:
            self.dir = 1 if dx > 0 else -1

    def build(self):
        s = self.size
        Color(*self.fin)
        self.tail = Triangle(points=[0] * 6)
        self.topfin = Triangle(points=[0] * 6)
        Color(*self.body)
        self.body_e = Ellipse(size=(2 * s, 1.6 * s))
        Color(*self.belly)
        self.belly_e = Ellipse(size=(1.4 * s, 0.7 * s))
        Color(*self.fin)
        self.sidefin = Ellipse(size=(s * 0.4, s * 0.3))
        Color(1, 0.45, 0.6, 0.65)
        self.blush = Ellipse(size=(s * 0.4, s * 0.25))
        Color(1, 1, 1)
        self.eye = Ellipse(size=(s * 0.64, s * 0.64))
        Color(0.12, 0.1, 0.2)
        self.pupil = Ellipse(size=(s * 0.44, s * 0.44))
        Color(1, 1, 1)
        self.hl1 = Ellipse(size=(s * 0.16, s * 0.16))
        self.hl2 = Ellipse(size=(s * 0.08, s * 0.08))
        self.smile_c = Color(0.6, 0.25, 0.35, 1)
        self.smile = Line(points=[0] * 6, width=1.4 * SC)
        self.open_c = Color(0.8, 0.25, 0.35, 0)
        self.open_m = Ellipse(size=(s * 0.24, s * 0.24))
        self.piece_c = Color(0.85, 0.55, 0.35, 0)
        self.piece = Ellipse(size=(6 * SC, 6 * SC))

    def draw(self):
        s, d, x = self.size, self.dir, self.x
        wob = math.sin(self.phase)
        y = self.y + math.sin(self.phase * 0.5) * 2 * SC

        bx = x - d * s * 0.85
        tipx = x - d * s * 1.65
        self.tail.points = [bx, y,
                            tipx, y + s * 0.6 + wob * s * 0.25,
                            tipx, y - s * 0.6 + wob * s * 0.25]
        self.topfin.points = [x - s * 0.5, y + s * 0.65,
                              x + s * 0.2, y + s * 0.65,
                              x - s * 0.15, y + s * 1.2 + wob * s * 0.1]
        self.body_e.pos = (x - s, y - s * 0.8)
        self.belly_e.pos = (x - s * 0.7, y - s * 0.75)
        self.sidefin.pos = (x - d * s * 0.35 - s * 0.2, y - s * 0.3 + wob * s * 0.08)
        self.blush.pos = (x + d * s * 0.3 - s * 0.2, y - s * 0.3)

        ex, ey = x + d * s * 0.5, y + s * 0.2
        px = ex + d * s * 0.05
        self.eye.pos = (ex - s * 0.32, ey - s * 0.32)
        self.pupil.pos = (px - s * 0.22, ey - s * 0.22)
        self.hl1.pos = (px - s * 0.02, ey + s * 0.04)
        self.hl2.pos = (px - s * 0.14, ey - s * 0.14)

        mx, my = x + d * s * 0.85, y - s * 0.15
        open_mouth = self.hungry and not self.carry
        self.smile_c.a = 0 if open_mouth else 1
        self.open_c.a = 1 if open_mouth else 0
        self.smile.points = [mx - s * 0.12, my + s * 0.04,
                             mx, my - s * 0.08,
                             mx + s * 0.12, my + s * 0.04]
        self.open_m.pos = (mx - s * 0.12, my - s * 0.12)
        self.piece_c.a = 1 if self.carry else 0
        self.piece.pos = (mx + d * s * 0.05 - 3 * SC, my - 3 * SC)


# =====================================================================
#  КРЕВЕТКА
# =====================================================================
class Shrimp:
    SEGMENTS = [(-0.95, 0.0, 0.4), (-0.45, 0.15, 0.48),
                (0.1, 0.22, 0.52), (0.75, 0.12, 0.62)]

    def __init__(self, w):
        self.x = random.uniform(40 * SC, w - 40 * SC)
        self.size = random.uniform(11, 16) * SC
        self.speed = random.uniform(20, 35) * SC
        self.body = random.choice([(1.00, 0.62, 0.55), (1.00, 0.78, 0.55), (0.95, 0.70, 0.85)])
        self.dark = tuple(c * 0.85 for c in self.body)
        self.dir = random.choice([-1, 1])
        self.tx = self.x
        self.phase = random.uniform(0, 6.28)
        self.pause = 0
        self.moving = False
        self.hungry = False
        self.expect = 0
        self.got = 0
        self.munch = 0

    def update(self, dt, w, floor_food):
        self.phase += dt * 10
        self.moving = False
        if self.munch > 0:
            self.munch -= dt
        if floor_food:
            target = min(floor_food, key=lambda f: abs(f[0] - self.x))
            self.tx = target[0]
            speed = self.speed * 3
            self.hungry = True
        elif self.expect > 0 or self.munch > 0:
            self.hungry = True
            return
        else:
            self.hungry = False
            speed = self.speed
            if self.pause > 0:
                self.pause -= dt
                return
            if abs(self.tx - self.x) < 6 * SC:
                self.tx = random.uniform(40 * SC, w - 40 * SC)
                self.pause = random.uniform(0.5, 2.5)
                return
        dx = self.tx - self.x
        if abs(dx) > 2 * SC:
            self.dir = 1 if dx > 0 else -1
            self.x += self.dir * speed * dt
            self.moving = True

    def build(self):
        s = self.size
        Color(*self.dark)
        self.ant1 = Line(points=[0] * 6, width=1.2 * SC)
        self.ant2 = Line(points=[0] * 6, width=1.2 * SC)
        self.legs = [Line(points=[0] * 4, width=1.3 * SC) for _ in range(4)]
        self.tail = Triangle(points=[0] * 6)
        Color(*self.body)
        self.segs = [Ellipse(size=(2 * r * s, 2 * r * s)) for _, _, r in self.SEGMENTS]
        Color(1, 0.4, 0.55, 0.7)
        self.blush = Ellipse(size=(s * 0.4, s * 0.22))
        Color(1, 1, 1)
        self.eye = Ellipse(size=(s * 0.52, s * 0.52))
        Color(0.12, 0.1, 0.2)
        self.pupil = Ellipse(size=(s * 0.34, s * 0.34))
        Color(1, 1, 1)
        self.hl = Ellipse(size=(s * 0.12, s * 0.12))
        self.smile_c = Color(0.6, 0.25, 0.35, 1)
        self.smile = Line(points=[0] * 6, width=1.3 * SC)
        self.open_c = Color(0.8, 0.25, 0.35, 0)
        self.open_m = Ellipse(size=(s * 0.2, s * 0.2))

    def draw(self):
        s, d, x = self.size, self.dir, self.x
        wob = math.sin(self.phase)
        y = FLOOR + 2 * SC
        if self.moving:
            y += abs(wob) * 4 * SC
        if self.munch > 0:
            y += abs(math.sin(self.munch * 18)) * 4 * SC

        hx = x + d * s * 1.0
        self.ant1.points = [hx, y + s * 0.6,
                            hx + d * s * 0.8, y + s * 1.3 + wob * s * 0.15,
                            hx + d * s * 1.6, y + s * 1.2 + wob * s * 0.3]
        self.ant2.points = [hx, y + s * 0.5,
                            hx + d * s * 1.0, y + s * 0.9 + wob * s * 0.1,
                            hx + d * s * 1.8, y + s * 0.6 + wob * s * 0.2]
        for i, leg in enumerate(self.legs):
            lx = x - d * s * (i * 0.35 - 0.5)
            leg.points = [lx, y - s * 0.2,
                          lx + math.sin(self.phase + i) * s * 0.2, y - s * 0.65]
        tx = x - d * s * 1.2
        self.tail.points = [tx, y + s * 0.05,
                            tx - d * s * 0.8, y + s * 0.55 + wob * s * 0.1,
                            tx - d * s * 0.8, y - s * 0.35 + wob * s * 0.1]
        for e, (ox, oy, r) in zip(self.segs, self.SEGMENTS):
            e.pos = (x + d * ox * s - r * s, y + oy * s - r * s)
        self.blush.pos = (x + d * s * 0.7 - s * 0.2, y - s * 0.22)
        ex, ey = x + d * s * 0.95, y + s * 0.3
        self.eye.pos = (ex - s * 0.26, ey - s * 0.26)
        self.pupil.pos = (ex + d * s * 0.03 - s * 0.17, ey - s * 0.17)
        self.hl.pos = (ex + d * s * 0.03 - s * 0.01, ey + s * 0.02)
        mx, my = x + d * s * 1.15, y - s * 0.1
        open_mouth = self.hungry or self.munch > 0
        self.smile_c.a = 0 if open_mouth else 1
        self.open_c.a = 1 if open_mouth else 0
        self.smile.points = [mx - s * 0.1, my + s * 0.03, mx, my - s * 0.06,
                             mx + s * 0.1, my + s * 0.03]
        self.open_m.pos = (mx - s * 0.1, my - s * 0.1)


# =====================================================================
#  АКВАРИУМ
# =====================================================================
class Aquarium(Widget):
    def __init__(self, **kwargs):
        super().__init__(**kwargs)
        self.fish = []
        self.shrimp = []
        self.food = []       # [x, y, сколько лежит на песке]
        self.hearts = []     # [x, y, жизнь]
        self.bubbles = []    # [x, y, радиус, скорость]
        self.fed = 0
        self.shown_fed = -1
        self.last_feed = 0
        self.t = 0
        self.food_shown = 0
        self.hearts_shown = 0
        self.prev_mag = None
        self.sensor_ok = False
        self.power = 0.0
        self.flash = 0.0
        self.status_timer = 0.0
        self.idle_timer = 2.0

        self.sounds = Sounds()

        self.label = Label(text="", size_hint=(None, None), font_size=26,
                           color=(1, 1, 1, 1))
        self.status = Label(text="", size_hint=(None, None), font_size=16,
                            color=(1, 1, 1, 0.9))
        self.add_widget(self.label)
        self.add_widget(self.status)
        self.bind(size=self.layout)

        if accelerometer:
            try:
                accelerometer.enable()
            except Exception:
                pass

        Clock.schedule_interval(self.update, 1 / FPS)

    # ---------- создание сцены ----------
    def spawn(self, w, h):
        global SC, FLOOR
        SC = max(0.8, min(3.0, min(w, h) / 420.0))
        FLOOR = 34.0 * SC

        self.fish = [Fish(w, h) for _ in range(FISH_COUNT)]
        self.shrimp = [Shrimp(w) for _ in range(SHRIMP_COUNT)]
        self.bubbles = [[random.uniform(0, w), random.uniform(0, h),
                         random.uniform(3, 9) * SC, random.uniform(15, 40) * SC]
                        for _ in range(24)]

        with self.canvas.before:
            Color(0.55, 0.82, 0.95)
            self.bg1 = Rectangle()
            Color(0.65, 0.88, 0.98)
            self.bg2 = Rectangle()
            self.weeds = []
            for i in range(7):
                col = (0.35, 0.8, 0.55) if i % 2 else (0.45, 0.88, 0.6)
                Color(*col)
                ln = Line(points=[0] * 18, width=4 * SC, cap="round", joint="round")
                self.weeds.append((ln, (70 + (i * 37) % 60) * SC))
            Color(1.0, 0.92, 0.7)
            self.sand = Rectangle()
            Color(1, 1, 1, 0.8)
            self.bubble_g = [Line(circle=(0, 0, b[2]), width=1.2 * SC) for b in self.bubbles]
            for sh in self.shrimp:
                sh.build()
            for f in self.fish:
                f.build()
            Color(0.85, 0.55, 0.35)
            self.food_g = [Ellipse(size=(8 * SC, 8 * SC), pos=(-50, -50))
                           for _ in range(MAX_FOOD)]
            self.heart_g = []
            for _ in range(MAX_HEARTS):
                c = Color(1, 0.4, 0.6, 0)
                self.heart_g.append((c, Ellipse(size=(7 * SC, 7 * SC)),
                                     Ellipse(size=(7 * SC, 7 * SC)),
                                     Triangle(points=[0] * 6)))
        self.label.font_size = 26 * SC
        self.status.font_size = 16 * SC
        self.layout()

    def layout(self, *args):
        w, h = self.size
        self.label.size = (w, 40 * SC)
        self.label.text_size = self.label.size
        self.label.halign = "center"
        self.label.pos = (0, h - 55 * SC)
        self.status.size = (w, 24 * SC)
        self.status.text_size = self.status.size
        self.status.halign = "center"
        self.status.pos = (0, 4)
        if self.fish:
            self.bg1.size = (w, h)
            self.bg2.pos = (0, h * 0.5)
            self.bg2.size = (w, h * 0.5)
            self.sand.size = (w, 30 * SC)

    # ---------- кормление ----------
    def drop_food(self, x=None):
        now = time.time()
        if now - self.last_feed < COOLDOWN:
            return
        self.last_feed = now
        self.flash = 1.0
        self.sounds.play("splash", 0.9, gap=0.2)
        cx = x if x is not None else self.width / 2
        for _ in range(min(12, MAX_FOOD - len(self.food))):
            self.food.append([cx + random.uniform(-70, 70) * SC,
                              self.height - random.uniform(10, 50) * SC, 0])

    def read_shake(self):
        if not accelerometer:
            return
        try:
            x, y, z = accelerometer.acceleration
        except Exception:
            return
        if x is None:
            return
        self.sensor_ok = True
        mag = math.sqrt(x * x + y * y + z * z)
        jerk = 0.0 if self.prev_mag is None else abs(mag - self.prev_mag)
        self.prev_mag = mag
        strength = max(abs(mag - GRAVITY), jerk)
        self.power = max(self.power * 0.9, strength)
        if abs(mag - GRAVITY) > SHAKE_DELTA or jerk > JERK_DELTA:
            self.drop_food()

    def on_touch_down(self, touch):
        self.drop_food(touch.x)
        return True

    def add_heart(self, x, y):
        if len(self.hearts) < MAX_HEARTS:
            self.hearts.append([x, y, 1.0])

    # ---------- поведение ----------
    def try_catch(self, fish):
        """Рыбка хватает кусочек, чуть-чуть кушает сама и несёт остаток креветке."""
        for f in self.food:
            if (f[1] > FLOOR + 16 * SC
                    and math.hypot(f[0] - fish.x, f[1] - fish.y) < fish.size * 1.1 + 6 * SC):
                self.food.remove(f)
                self.fed += 1
                self.add_heart(fish.x, fish.y + fish.size)
                self.sounds.play("nom", 0.8, gap=0.06)
                if self.shrimp and sum(s.expect for s in self.shrimp) < MAX_CARRIERS:
                    sh = min(self.shrimp, key=lambda s: abs(s.x - fish.x) * 0.5
                             + s.got * 40 + s.expect * 80)
                    fish.carry = sh
                    fish.carry_time = 0
                    sh.expect += 1
                return

    def try_deliver(self, fish):
        sh = fish.carry
        gx, gy = sh.x, FLOOR + sh.size * 2.4
        if math.hypot(fish.x - gx, fish.y - gy) < fish.size * 0.8 + 8 * SC:
            sh.munch = 0.7
            sh.got += 1
            self.fed += 1
            self.add_heart(sh.x, FLOOR + sh.size * 2.2)
            self.add_heart(fish.x, fish.y + fish.size)
            self.sounds.play("chirp", 0.9, gap=0.15)
            self.sounds.play("click", 0.8, gap=0.1)
            fish.carry = None
        elif fish.carry_time > 10:
            fish.carry = None
            self.fed += 1

    def try_eat_floor(self, sh):
        for f in self.food:
            if abs(f[0] - sh.x) < sh.size * 1.3 and f[1] <= FLOOR + 20 * SC:
                self.food.remove(f)
                self.fed += 1
                sh.munch = 0.5
                self.add_heart(sh.x, FLOOR + sh.size * 2)
                self.sounds.play("click", 0.9, gap=0.08)
                return

    # ---------- главный цикл ----------
    def update(self, dt):
        dt = min(dt, 0.1)
        w, h = self.size
        if not self.fish:
            if w < 200:
                return
            self.spawn(w, h)
        self.t += dt
        self.read_shake()
        if self.flash > 0:
            self.flash -= dt

        for f in self.food:
            if f[1] > FLOOR:
                f[1] = max(FLOOR, f[1] - 75 * SC * dt)
            else:
                f[2] += dt
        self.food = [f for f in self.food if f[2] < 10]
        water_food = [f for f in self.food if f[1] > FLOOR + 26 * SC]
        floor_food = [f for f in self.food if f[1] <= FLOOR + 11 * SC]

        for sh in self.shrimp:
            sh.expect = 0
        for fish in self.fish:
            if fish.carry:
                fish.carry.expect += 1

        for fish in self.fish:
            fish.update(dt, w, h, water_food)
            if fish.carry:
                self.try_deliver(fish)
            else:
                self.try_catch(fish)

        for sh in self.shrimp:
            sh.update(dt, w, floor_food)
            self.try_eat_floor(sh)

        # рыбки иногда булькают и пускают пузырёк
        self.idle_timer -= dt
        if self.idle_timer <= 0:
            self.idle_timer = random.uniform(1.2, 3.5)
            fish = random.choice(self.fish)
            self.sounds.play("bloop", 0.5, gap=0.3)
            b = random.choice(self.bubbles)
            b[0] = fish.x + fish.dir * fish.size * 1.0
            b[1] = fish.y

        for hrt in self.hearts:
            hrt[1] += 40 * SC * dt
            hrt[2] -= dt * 0.8
        self.hearts = [x for x in self.hearts if x[2] > 0]

        for b in self.bubbles:
            b[1] += b[3] * dt
            b[0] += math.sin(self.t * 2 + b[2]) * 10 * SC * dt
            if b[1] > h + 10:
                b[1] = -10
                b[0] = random.uniform(0, w)

        if self.fed != self.shown_fed:
            self.shown_fed = self.fed
            self.label.text = f"Накормлено: {self.fed}"

        self.status_timer += dt
        if self.status_timer > 0.25:
            self.status_timer = 0
            if self.flash > 0:
                txt = "Кормим!"
            elif not accelerometer:
                txt = "Датчика нет: тапай по экрану"
            elif not self.sensor_ok and self.t > 3:
                txt = "Датчик молчит: тапай по экрану"
            else:
                txt = f"Датчик: {round(self.power * 2) / 2:.1f}"
            if txt != self.status.text:
                self.status.text = txt

        self.draw(w)

    # ---------- обновление картинки ----------
    def draw(self, w):
        for i, (ln, base_h) in enumerate(self.weeds):
            bx = w * (i + 0.5) / 7
            pts = []
            for k in range(9):
                pts.append(bx + math.sin(self.t * 1.5 + k * 0.6 + bx) * (k * 2.2 * SC))
                pts.append(FLOOR - 9 * SC + k * base_h / 8)
            ln.points = pts

        for line, b in zip(self.bubble_g, self.bubbles):
            line.circle = (b[0], b[1], b[2])

        for sh in self.shrimp:
            sh.draw()
        for fish in self.fish:
            fish.draw()

        for i, f in enumerate(self.food):
            self.food_g[i].pos = (f[0] - 4 * SC, f[1] - 4 * SC)
        for i in range(len(self.food), self.food_shown):
            self.food_g[i].pos = (-50, -50)
        self.food_shown = len(self.food)

        for i, (x, y, life) in enumerate(self.hearts):
            c, e1, e2, tri = self.heart_g[i]
            c.a = max(life, 0)
            e1.pos = (x - 6 * SC, y)
            e2.pos = (x - 1 * SC, y)
            tri.points = [x - 6 * SC, y + 3 * SC, x + 6 * SC, y + 3 * SC, x, y - 6 * SC]
        for i in range(len(self.hearts), self.hearts_shown):
            self.heart_g[i][0].a = 0
        self.hearts_shown = len(self.hearts)


class FishApp(App):
    def build(self):
        return Aquarium()

    def on_pause(self):
        # на Android: не закрывать игру при сворачивании, датчик выключаем
        if accelerometer:
            try:
                accelerometer.disable()
            except Exception:
                pass
        return True

    def on_resume(self):
        if accelerometer:
            try:
                accelerometer.enable()
            except Exception:
                pass

    def on_stop(self):
        if accelerometer:
            try:
                accelerometer.disable()
            except Exception:
                pass


if __name__ == "__main__":
    FishApp().run()
