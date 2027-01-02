import sys, ctypes
ctypes.windll.shcore.SetProcessDpiAwareness(2)
from PIL import ImageGrab
n,*r=sys.argv[1:]; r=list(map(int,r)); ImageGrab.grab(tuple(r)).save(n+'.png')
