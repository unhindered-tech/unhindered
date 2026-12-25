"""Full-screen calibration overlay: shows where to look and what to do."""
import tkinter as tk

BG, FG, MARK = "#101418", "#e8e8e8", "#ffb000"


class Overlay:
    def __init__(self):
        self.root = tk.Tk()
        self.root.title("unhindered calibration")
        self.w, self.h = self.root.winfo_screenwidth(), self.root.winfo_screenheight()
        self.root.geometry("%dx%d+0+0" % (self.w, self.h))
        self.root.attributes("-fullscreen", True)
        self.root.attributes("-topmost", True)
        self.root.configure(bg=BG, cursor="none")
        self.c = tk.Canvas(self.root, bg=BG, highlightthickness=0)
        self.c.pack(fill="both", expand=True)
        self.root.update()

    def spot(self, where):
        m, w, h = 60, self.w, self.h
        return {"centre": (w / 2, h / 2), "left": (m, h / 2), "right": (w - m, h / 2),
                "up": (w / 2, m), "down": (w / 2, h - m)}[where]

    def show(self, where, title, lines, note=""):
        c = self.c
        c.delete("all")
        x, y = self.spot(where)
        for r, width in ((40, 3), (22, 3)):
            c.create_oval(x - r, y - r, x + r, y + r, outline=MARK, width=width)
        c.create_oval(x - 6, y - 6, x + 6, y + 6, fill=MARK, outline="")
        c.create_line(x - 55, y, x + 55, y, fill=MARK)
        c.create_line(x, y - 55, x, y + 55, fill=MARK)
        ty = self.h * (0.30 if where == "down" else 0.64)
        c.create_text(self.w / 2, ty, text=title, fill=MARK, font=("TkDefaultFont", 26, "bold"))
        body = c.create_text(self.w / 2, ty + 34, text="\n".join(lines), fill=FG, font=("TkDefaultFont", 17),
                             anchor="n", justify="center")
        if note:
            c.create_text(self.w / 2, c.bbox(body)[3] + 30, text=note, fill="#ff6060", font=("TkDefaultFont", 16, "bold"))
        self.root.update()

    def close(self):
        self.root.destroy()
