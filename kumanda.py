import tkinter as tk
from tkinter import ttk
import serial
import threading
import time

# Seri port nesnesi
ser = None
is_connected = False

def baglan():
    global ser, is_connected
    port = port_entry.get()
    try:
        # Deneyapkart kodu ile aynı baud rate (115200)
        ser = serial.Serial(port, 115200, timeout=1)
        is_connected = True
        durum_label.config(text=f"Durum: Bağlandı ({port})", fg="green")
        
        # Geribildirimleri okumak için arka plan thread'i başlat
        threading.Thread(target=geribildirim_oku, daemon=True).start()
    except Exception as e:
        durum_label.config(text=f"Hata: Bağlanılamadı! ({e})", fg="red")

def veri_gonder(*args):
    if is_connected and ser:
        sag_pwm = sag_slider.get()
        sol_pwm = sol_slider.get()
        yon = yon_var.get()
        
        # Format: SAG_PWM,SOL_PWM,YON\n
        veri = f"{sag_pwm},{sol_pwm},{yon}\n"
        try:
            ser.write(veri.encode('utf-8'))
        except Exception as e:
            print("Gönderme Hatası:", e)

def geribildirim_oku():
    global is_connected
    while is_connected and ser:
        try:
            if ser.in_waiting > 0:
                # Deneyapkart'tan gelen yanıtı oku
                gelen_mesaj = ser.readline().decode('utf-8').strip()
                if gelen_mesaj:
                    geribildirim_label.config(text=gelen_mesaj)
        except:
            pass
        time.sleep(0.05) # İşlemciyi yormamak için küçük bir bekleme

def durdur():
    sag_slider.set(0)
    sol_slider.set(0)
    yon_var.set(0)
    veri_gonder()

# --- Arayüz (GUI) Kurulumu ---
root = tk.Tk()
root.title("Deneyapkart Motor Kontrol Paneli")
root.geometry("450x450")
root.configure(padx=20, pady=20)

# Port Bağlantı Alanı
frame_baglanti = tk.Frame(root)
frame_baglanti.pack(pady=10)
tk.Label(frame_baglanti, text="COM Port (Örn: COM3 veya /dev/ttyUSB0):").pack(side=tk.LEFT)
port_entry = tk.Entry(frame_baglanti, width=10)
port_entry.insert(0, "COM3")
port_entry.pack(side=tk.LEFT, padx=5)
tk.Button(frame_baglanti, text="Bağlan", command=baglan).pack(side=tk.LEFT)

durum_label = tk.Label(root, text="Durum: Bağlı Değil", fg="red", font=("Arial", 10, "bold"))
durum_label.pack()

ttk.Separator(root, orient='horizontal').pack(fill='x', pady=15)

# Motor Kontrol Alanı
tk.Label(root, text="MOTOR HIZ KONTROLÜ", font=("Arial", 12, "bold")).pack()

# Sağ Motor Slider
tk.Label(root, text="Sağ Motor PWM (0-255)").pack()
sag_slider = tk.Scale(root, from_=0, to=255, orient=tk.HORIZONTAL, length=300, command=veri_gonder)
sag_slider.pack()

# Sol Motor Slider
tk.Label(root, text="Sol Motor PWM (0-255)").pack()
sol_slider = tk.Scale(root, from_=0, to=255, orient=tk.HORIZONTAL, length=300, command=veri_gonder)
sol_slider.pack()

# Yön Seçimi
tk.Label(root, text="HAREKET YÖNÜ", font=("Arial", 12, "bold")).pack(pady=(15, 5))
yon_var = tk.IntVar(value=0)
frame_yon = tk.Frame(root)
frame_yon.pack()
tk.Radiobutton(frame_yon, text="İleri (1)", variable=yon_var, value=1, command=veri_gonder).pack(side=tk.LEFT, padx=10)
tk.Radiobutton(frame_yon, text="Dur (0)", variable=yon_var, value=0, command=veri_gonder).pack(side=tk.LEFT, padx=10)
tk.Radiobutton(frame_yon, text="Geri (2)", variable=yon_var, value=2, command=veri_gonder).pack(side=tk.LEFT, padx=10)

# Acil Stop Butonu
tk.Button(root, text="ACİL DURDUR", bg="red", fg="white", font=("Arial", 12, "bold"), command=durdur).pack(pady=15)

ttk.Separator(root, orient='horizontal').pack(fill='x', pady=5)

# Geribildirim Ekranı
tk.Label(root, text="Cihazdan Gelen Geribildirim:", font=("Arial", 10, "italic")).pack()
geribildirim_label = tk.Label(root, text="-", fg="blue", font=("Consolas", 11, "bold"))
geribildirim_label.pack()

root.mainloop()