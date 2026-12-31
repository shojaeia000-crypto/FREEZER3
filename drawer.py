import os
from pathlib import Path
from PySide6.QtGui import QImageReader
from PySide6.QtCore import QSize, QTimer
from PySide6.QtCore import Qt, QRectF, QPointF, QVariantAnimation, QEasingCurve
from PySide6.QtGui import QPainter, QPen, QFont, QColor, QPixmap, QPainterPath
from PySide6.QtWidgets import QWidget
from functools import partial

import windows

PAPER = "#111318"
INK = "#F6F7FA"
MUTED = "#ADB6C6"
PURPLE = "#435373"
LILAC = "#22252E"
PEACH = "#303745"


class Drawer(QWidget):
    def __init__(self, app, logo):
        flags = Qt.Tool | Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.WindowDoesNotAcceptFocus
        super().__init__(None,flags)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setAttribute(Qt.WA_ShowWithoutActivating)
        self.setWindowTitle("Freezer")
        self.setMouseTracking(True)
        self.app = app
        self.wall_stamp = None
        self.tint = QColor(8,21,46,211)
        self.accent = QColor(165,199,238)
        self.wall_timer = QTimer(self)
        self.wall_timer.timeout.connect(self.sync_wallpaper)
        self.wall_timer.start(30000)
        self.sync_wallpaper()
        self.logo = QPixmap(str(logo))
        self.message = "Starting..."
        self.preview = self.error = ""
        self.pick = False
        self.actions = []
        self.hover = self.drag = self.pressed = None
        self.levels = [0.0]*11
        self.resize(368,62)
        self.move(self.screen().availableGeometry().center().x()-184,18)
        self.animation = QVariantAnimation(self)
        self.animation.setDuration(175)
        self.animation.setEasingCurve(QEasingCurve.OutCubic)
        self.animation.valueChanged.connect(lambda value:self.resize(368,int(value)))
        self.goal = 62

    def sync_wallpaper(self):
        path = Path(os.environ["APPDATA"])/"Microsoft/Windows/Themes/TranscodedWallpaper"
        try:
            stamp = path.stat().st_mtime_ns
        except OSError:
            return
        if stamp == self.wall_stamp:
            return
        reader = QImageReader(str(path))
        reader.setDecideFormatFromContent(True)
        reader.setScaledSize(QSize(48,32))
        image = reader.read()
        if image.isNull():
            return
        self.wall_stamp = stamp
        samples = sorted((image.pixelColor(x,y) for y in range(image.height())
                          for x in range(image.width())), key=lambda color:color.lightness())
        dark = samples[len(samples)//2]
        bright = samples[int(len(samples)*0.92)]
        self.tint = QColor.fromHsl(dark.hslHue(),min(150,dark.hslSaturation()),25,211)
        self.accent = QColor.fromHsl(bright.hslHue(),min(170,bright.hslSaturation()),199)
        self.update()

    def fit(self,height):
        if height == self.goal:
            return
        self.goal = height
        area = self.screen().availableGeometry()
        if self.y()+height > area.bottom():
            self.move(self.x(),max(area.top(),area.bottom()-height))
        self.animation.stop()
        self.animation.setStartValue(self.height())
        self.animation.setEndValue(height)
        self.animation.start()

    def hit(self,event):
        for box,callback in reversed(self.actions):
            x,y,r,b = box
            if x<=event.position().x()<=r and y<=event.position().y()<=b:
                return box,callback
        return None,None

    def mousePressEvent(self,event):
        self.pressed = self.hit(event)[0]
        if not self.pressed and event.position().y()<60:
            self.drag = event.position().toPoint()

    def mouseMoveEvent(self,event):
        if self.drag is not None:
            self.move(event.globalPosition().toPoint()-self.drag)
        else:
            self.hover = self.hit(event)[0]
            self.setCursor(Qt.PointingHandCursor if self.hover else Qt.ArrowCursor)
            self.update()

    def leaveEvent(self,event):
        self.hover = None
        self.update()

    def mouseReleaseEvent(self,event):
        self.drag = None
        box,callback = self.hit(event)
        if callback and box == self.pressed:
            self.hover = None
            callback()

    def text(self,x,y,value,size=13,color=INK,bold=False,anchor="w"):
        font = QFont("Segoe UI")
        font.setPixelSize(size)
        font.setWeight(QFont.DemiBold if bold else QFont.Normal)
        self.p.setFont(font)
        self.p.setPen(QColor(color))
        width = self.p.fontMetrics().horizontalAdvance(value)+4
        left = x-{"w":0,"center":width/2,"e":width}[anchor]
        self.p.drawText(QRectF(left,y-14,width,28),Qt.AlignCenter,value)

    def button(self,box,title,action,color=INK,size=13):
        self.actions.append((box,action))
        x,y,r,b = box
        self.text((x+r)/2,(y+b)/2,title,size,self.accent.lighter(115) if box==self.hover else color,True,"center")

    def draw(self):
        self.update()

    def toggle(self):
        if self.app.preferences:
            self.app.close_preferences()
        else:
            self.app.open_preferences()

    def edit_shortcut(self):
        self.error = ""
        self.app.guard.capture = None if self.app.guard.capture else self.app.events
        self.draw()

    def wave(self,level):
        self.levels = self.levels[1:]+[level]
        self.update()

    def draw_wave(self):
        for i,base in enumerate((3,6,11,7,17,23,11,16,7,5,3)):
            live = self.app.state=="listen"
            h = 3+round(self.levels[i]*25) if live else base
            x = 165+i*6
            shade = self.accent.lighter(115) if live else self.accent
            pen = QPen(shade,3.0)
            pen.setCapStyle(Qt.RoundCap)
            self.p.setPen(pen)
            self.p.drawLine(QPointF(x,31-h/2),QPointF(x,31+h/2))

    def paintEvent(self,event):
        self.p = QPainter(self)
        try:
            self.p.setRenderHints(QPainter.Antialiasing | QPainter.SmoothPixmapTransform | QPainter.TextAntialiasing)
            self.paint_panel()
        finally:
            self.p.end()

    def paint_panel(self):
        app = self.app
        self.actions.clear()
        p = self.p
        p.setPen(QPen(QColor(255,255,255,68),0.9))
        p.setBrush(self.tint)
        p.drawRoundedRect(QRectF(1,1,self.width()-2,self.height()-2),30,30)
        p.drawPixmap(15,12,38,38,self.logo)
        self.text(59,20,"Freezer",17,INK,True)
        shortcut = app.shortcut.label if app.shortcut else "Starting…"
        self.text(59,41,"Listening…" if app.state=="listen" else shortcut,12,"#D7E2F3")
        self.draw_wave()
        language = {"Persian":"FA","English":"EN","Mixed":"Mix"}[app.mode]
        if app.output!="Off":
            language += "→"+("EN" if app.output=="English" else "FA")
        self.button((245,16,303,46),language,self.toggle,INK,12)
        self.button((305,16,330,46),"−",app.hide,MUTED,18)
        self.button((330,16,358,46),"",self.toggle)
        d = -1 if app.preferences else 1
        p.setPen(QPen(QColor(INK),1.7,Qt.SolidLine,Qt.RoundCap,Qt.RoundJoin))
        p.setBrush(Qt.NoBrush)
        arrow = QPainterPath(QPointF(338,31-d*2))
        arrow.lineTo(344,31+d*2)
        arrow.lineTo(350,31-d*2)
        p.drawPath(arrow)
        y = 62
        if app.state in ("warm","finish","problem") or "paused" in self.message or "No speech" in self.message:
            self.text(22,y+6,self.message,12,"#FFBC95" if app.state=="problem" else MUTED)
            y += 26
        if self.preview:
            words = self.preview.split()
            excerpt = " ".join(words[-20:])
            if len(words)>20:
                excerpt = "… " + excerpt
            font = QFont("Segoe UI")
            font.setPixelSize(14)
            p.setFont(font)
            p.setPen(QColor(INK))
            align = Qt.AlignRight if any("آ" <= ch <= "ی" for ch in excerpt) else Qt.AlignLeft
            bounds = p.drawText(QRectF(22,y+2,245,240),Qt.TextWrapAnywhere | Qt.TextWordWrap | align,excerpt)
            if app.state not in ("listen","finish"):
                self.button((275,y-3,311,y+29),"",app.copy_last)
                self.button((314,y-3,350,y+29),"",app.dismiss_preview)
                p.setBrush(Qt.NoBrush)
                p.setPen(QPen(self.accent if self.hover==(275,y-3,311,y+29) else QColor(INK),1.5))
                p.drawRoundedRect(QRectF(286,y+5,11,13),2,2)
                p.setBrush(self.tint)
                p.drawRoundedRect(QRectF(290,y+9,11,13),2,2)
                p.setPen(QPen(QColor("#FFAC9B") if self.hover==(314,y-3,350,y+29) else QColor(INK),1.7,Qt.SolidLine,Qt.RoundCap))
                p.drawLine(327,y+8,337,y+18)
                p.drawLine(337,y+8,327,y+18)
            y += max(37,int(bounds.bottom())-y+13)
        if app.preferences:
            p.setPen(QColor("#44FFFFFF"))
            p.drawLine(20,y,348,y)
            self.choices(y+26,"Speak",("Persian","English","Mixed"),app.mode,app.choose)
            self.choices(y+68,"Translate",("Off","English","Persian"),app.output,app.set_output)
            self.text(24,y+108,"Model",13,MUTED)
            box = (92,y+89,346,y+127)
            self.actions.append((box,app.model_menu))
            tag = app.model if len(app.model)<29 else "…"+app.model[-26:]
            self.text(344,y+108,tag+"   ▾",13,self.accent if box==self.hover else INK,True,"e")
            y += 40
            if app.install_prompt:
                self.button((16,y+89,352,y+126),"Install model" + {"translategemma:4b":" · 3.3 GB","gemma3:12b":" · 8.15 GB"}.get(app.model," via Ollama"),app.prepare_model,self.accent,13)
                y += 42
            self.text(24,y+112,"Shortcut",13,MUTED)
            label = "Press keys · Esc cancels" if app.guard.capture else shortcut+"   ✎"
            self.actions.append(((104,y+92,349,y+131),self.edit_shortcut))
            self.text(344,y+112,label,14,self.accent if app.guard.capture or self.hover==self.actions[-1][0] else INK,True,"e")
            y += 137
            if self.error:
                self.text(24,y+10,self.error,12,"#FFBC95")
                y += 26
            p.setPen(QColor("#30FFFFFF"))
            p.drawLine(23,y,345,y)
            self.button((12,y+5,64,y+39),"Quit",app.close,MUTED)
            self.button((289,y+5,356,y+39),"Done",app.close_preferences,self.accent)
            y += 44
        self.fit(y+6 if app.preferences else y)

    def choices(self,y,title,names,current,command):
        self.text(24,y,title,13,MUTED)
        for i,name in enumerate(names):
            x = 106+i*81
            active = name==current
            self.button((x,y-18,x+81,y+18),name,partial(command,name),INK if active else MUTED)
            if active:
                self.p.setPen(QPen(self.accent,2,Qt.SolidLine,Qt.RoundCap))
                self.p.drawLine(x+27,y+15,x+54,y+15)
