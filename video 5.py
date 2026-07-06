import cv2
import numpy as np
import time
from collections import deque
import serial  # Seri haberleşme için eklendi

# --- SERİ PORT AYARLARI ---
# Deneyapkart'ınızın bağlı olduğu portu yazın (Örn: Windows için "COM3", Linux/Mac için "/dev/ttyUSB0")
SERIAL_PORT = "COM14"  
BAUD_RATE = 115200

try:
    ser = serial.Serial(SERIAL_PORT, BAUD_RATE, timeout=0.01)
    print(f"Başarılı: Deneyapkart'a bağlanıldı ({SERIAL_PORT})")
except Exception as e:
    print(f"Uyarı: Seri porta bağlanılamadı ({e}). Kod SİMÜLASYON modunda çalışıyor.")
    ser = None

# --- PENCERELER ---
CTRL_WIN = "AVP-01 - Kontrol Paneli"
MAIN_WIN = "AVP-01"

def nothing(x): pass

cv2.namedWindow(CTRL_WIN, cv2.WINDOW_NORMAL)
cv2.resizeWindow(CTRL_WIN, 380, 380)
cv2.createTrackbar("Kp", CTRL_WIN, 45, 100, nothing)
cv2.createTrackbar("Kd", CTRL_WIN, 15, 100, nothing)
cv2.createTrackbar("V-Lim", CTRL_WIN, 110, 255, nothing)
cv2.createTrackbar("S-Lim", CTRL_WIN, 255, 255, nothing)      # Siyah Hassasiyeti (Doygunluk)
cv2.createTrackbar("ROI Ust %", CTRL_WIN, 55, 95, nothing)     # Yukardan kesilecek pay
cv2.createTrackbar("ROI Alt %", CTRL_WIN, 0, 95, nothing)      # Asagidan kesilecek pay
cv2.createTrackbar("Hata Filtre", CTRL_WIN, 70, 100, nothing)  # Hata (error) EMA orani
cv2.createTrackbar("Motor Filtre", CTRL_WIN, 35, 100, nothing) # PWM cikis EMA orani

cv2.namedWindow(MAIN_WIN, cv2.WINDOW_NORMAL)

# --- RENK PALETI ---
BG          = (24, 24, 28)
PANEL_BG    = (34, 34, 40)
PANEL_EDGE  = (68, 68, 78)
HEADER_BG   = (44, 44, 52)
HEAD_STRIP  = (50, 50, 58)
ACCENT      = (255, 205, 40)   # teal/cyan vurgu
ACCENT_OK   = (90, 220, 110)   # yesil (takip ediliyor)
ACCENT_WARN = (60, 60, 235)    # kirmizi (kayip)
ACCENT_R    = (40, 140, 255)   # turuncu (R motor)
TEXT_LIGHT  = (235, 235, 240)
TEXT_DIM    = (150, 150, 160)
GRID_LINE   = (60, 60, 68)

CANVAS_W, CANVAS_H = 1280, 720

def panel(img, x1, y1, x2, y2, title=None, accent=ACCENT):
    cv2.rectangle(img, (x1, y1), (x2, y2), PANEL_BG, -1)
    cv2.rectangle(img, (x1, y1), (x2, y2), PANEL_EDGE, 1)
    if title:
        cv2.rectangle(img, (x1, y1), (x2, y1 + 26), HEAD_STRIP, -1)
        cv2.line(img, (x1, y1 + 26), (x2, y1 + 26), accent, 2)
        cv2.putText(img, title, (x1 + 10, y1 + 18), cv2.FONT_HERSHEY_SIMPLEX, 0.45, TEXT_LIGHT, 1, cv2.LINE_AA)
        return y1 + 26
    return y1

def bar(img, x, y, w, h, pct, color):
    pct = max(0, min(100, pct))
    cv2.rectangle(img, (x, y), (x + w, y + h), (50, 50, 58), -1)
    cv2.rectangle(img, (x, y), (x + int(w * pct / 100), y + h), color, -1)
    cv2.rectangle(img, (x, y), (x + w, y + h), PANEL_EDGE, 1)

def fit_into(src, target_w, target_h):
    if src is None or src.size == 0 or target_w < 2 or target_h < 2:
        return np.zeros((max(2, target_h), max(2, target_w), 3), dtype=np.uint8)
    return cv2.resize(src, (target_w, target_h))

# --- DEGISKENLER ---
prev_error, prev_time = 0, time.time()
error_history = deque(maxlen=80)
smooth_error = 0
last_seen_side = 0  # -1: Sol, 1: Sağ
prev_l_pwm, prev_r_pwm = 60.0, 60.0
fullscreen = False
fps = 0.0
kart_geribildirim = "Kart baglantisi bekleniyor..."

cap = cv2.VideoCapture(1, cv2.CAP_DSHOW)

while True:
    loop_start = time.time()
    ret, frame = cap.read()
    if not ret: break

    # 1. PARAMETRELER
    kp = cv2.getTrackbarPos("Kp", CTRL_WIN) / 100.0
    kd = cv2.getTrackbarPos("Kd", CTRL_WIN) / 100.0
    v_lim = cv2.getTrackbarPos("V-Lim", CTRL_WIN)
    s_lim = cv2.getTrackbarPos("S-Lim", CTRL_WIN)
    roi_top_pct = cv2.getTrackbarPos("ROI Ust %", CTRL_WIN)
    roi_bot_pct = cv2.getTrackbarPos("ROI Alt %", CTRL_WIN)
    err_alpha = max(0.05, cv2.getTrackbarPos("Hata Filtre", CTRL_WIN) / 100.0)
    motor_alpha = max(0.05, cv2.getTrackbarPos("Motor Filtre", CTRL_WIN) / 100.0)

    h_raw, w_raw = frame.shape[:2]

    # --- ROI (Region of Interest) ---
    roi_y_start = int(h_raw * (roi_top_pct / 100.0))
    roi_y_end = int(h_raw * (1 - roi_bot_pct / 100.0))
    if roi_y_end - roi_y_start < 30:
        roi_y_end = min(h_raw, roi_y_start + 30)

    roi = frame[roi_y_start:roi_y_end, 0:w_raw]   
    h_roi, w_roi = roi.shape[:2]
    screen_center = w_roi // 2

    cv2.rectangle(frame, (0, roi_y_start), (w_raw, roi_y_end - 1), (0, 255, 255), 2)
    cv2.putText(frame, "ROI", (8, roi_y_start + 20), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (0, 255, 255), 2)

    # 2. ISLEME
    hsv = cv2.cvtColor(roi, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, np.array([0, 0, 0]), np.array([180, s_lim, v_lim]))
    kernel = np.ones((5, 5), np.uint8)
    clean_mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
    edges = cv2.Canny(clean_mask, 100, 200)

    contours, _ = cv2.findContours(clean_mask, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
    target_found = False
    cx, cy = screen_center, h_roi // 2

    if contours:
        c = max(contours, key=cv2.contourArea)
        if cv2.contourArea(c) > 500:
            target_found = True
            M = cv2.moments(c)
            if M["m00"] != 0:
                cx, cy = int(M["m10"] / M["m00"]), int(M["m01"] / M["m00"])
                raw_err = cx - screen_center

                smooth_error = (err_alpha * raw_err) + ((1 - err_alpha) * smooth_error)
                last_seen_side = 1 if smooth_error > 0 else -1

                dt = max(time.time() - prev_time, 0.01)
                pid = (kp * smooth_error) + (kd * (smooth_error - prev_error) / dt)
                prev_error, prev_time = smooth_error, time.time()

                l_pwm_raw = np.clip(60 + pid, 0, 100)
                r_pwm_raw = np.clip(60 - pid, 0, 100)
                l_pwm = (motor_alpha * l_pwm_raw) + ((1 - motor_alpha) * prev_l_pwm)
                r_pwm = (motor_alpha * r_pwm_raw) + ((1 - motor_alpha) * prev_r_pwm)
                prev_l_pwm, prev_r_pwm = l_pwm, r_pwm

                cv2.line(roi, (screen_center, h_roi // 2), (cx, cy), (0, 0, 255), 2)
                cv2.circle(roi, (cx, cy), 8, (0, 0, 255), -1)

    if not target_found:
        l_pwm, r_pwm = prev_l_pwm, prev_r_pwm

    error_history.append(smooth_error if target_found else 0)

    # ============================ SERİ PORT GÖNDERİMİ VE GERİBİLDİRİM ============================
    # Python motor verisini (0-100) Deneyapkart PWM standartına (0-255) dönüştürüyoruz
    sag_pwm_out = int(r_pwm * 2.55)
    sol_pwm_out = int(l_pwm * 2.55)
    
    # Yön Belirleme: Çizgi varsa İleri (1), Çizgi kaybolduysa güvenli duruş için Dur (0) yapıyoruz.
    # Eğer çizgi kaybolduğunda son yöne dönerek aramasını istersen "yon_out = 1" yapabilirsin.
    yon_out = 1 if target_found else 0 
    if yon_out == 0:
        sag_pwm_out, sol_pwm_out = 0, 0

    if ser and ser.is_open:
        # Format: SAG_MOTOR_PWM,SOL_MOTOR_PWM,MOTOR_HAREKET_YÖNÜ\n
        veri_paketi = f"{sag_pwm_out},{sol_pwm_out},{yon_out}\n"
        ser.write(veri_paketi.encode('utf-8'))

        # Deneyapkart'tan gelen anlık geribildirimi oku (Non-blocking)
        if ser.in_waiting > 0:
            try:
                kart_geribildirim = ser.readline().decode('utf-8').strip()
            except:
                pass
    # ==============================================================================================

    # ============================ 3. DASHBOARD ============================
    canvas = np.full((CANVAS_H, CANVAS_W, 3), BG, dtype=np.uint8)

    # --- HEADER ---
    cv2.rectangle(canvas, (0, 0), (CANVAS_W, 60), HEADER_BG, -1)
    cv2.putText(canvas, "AVP-01", (30, 32), cv2.FONT_HERSHEY_SIMPLEX, 0.9, TEXT_LIGHT, 2, cv2.LINE_AA)
    cv2.putText(canvas, "Arac Veri Paneli", (30, 50), cv2.FONT_HERSHEY_SIMPLEX, 0.35, TEXT_DIM, 1, cv2.LINE_AA)
    cv2.line(canvas, (0, 60), (CANVAS_W, 60), ACCENT, 2)

    # Deneyapkart Geribildirimini Header'da Canlı Göster
    cv2.putText(canvas, f"KART: {kart_geribildirim}", (320, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.45, ACCENT, 1, cv2.LINE_AA)

    status_color = ACCENT_OK if target_found else ACCENT_WARN
    status_text = "TAKIP EDILIYOR" if target_found else f"ARANIYOR ({'SAG' if last_seen_side == 1 else 'SOL'})"
    cv2.circle(canvas, (980, 30), 7, status_color, -1)
    cv2.putText(canvas, status_text, (1000, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.5, TEXT_LIGHT, 1, cv2.LINE_AA)
    cv2.putText(canvas, f"{fps:4.1f} FPS", (1190, 36), cv2.FONT_HERSHEY_SIMPLEX, 0.5, TEXT_DIM, 1, cv2.LINE_AA)

    # --- UST SIRA: KAMERA + SENSOR KARTLARI ---
    TOP_Y1, TOP_Y2 = 70, 500

    cam_x1, cam_y1, cam_x2, cam_y2 = 30, TOP_Y1, 800, TOP_Y2
    c_y = panel(canvas, cam_x1, cam_y1, cam_x2, cam_y2, "KAMERA")
    cam_img = fit_into(frame, cam_x2 - cam_x1 - 16, cam_y2 - c_y - 16)
    canvas[c_y + 8:c_y + 8 + cam_img.shape[0], cam_x1 + 8:cam_x1 + 8 + cam_img.shape[1]] = cam_img

    sx1, sx2 = 820, 1250
    card_h = (TOP_Y2 - TOP_Y1 - 20) // 3
    cards = [
        (mask, "RAW (ROI)", TOP_Y1),
        (clean_mask, "MORPH (ROI)", TOP_Y1 + card_h + 10),
        (edges, "EDGE (ROI)", TOP_Y1 + 2 * (card_h + 10)),
    ]
    for img_src, label, sy1 in cards:
        sy2 = sy1 + card_h
        sc_y = panel(canvas, sx1, sy1, sx2, sy2, label)
        s_img = fit_into(cv2.cvtColor(img_src, cv2.COLOR_GRAY2BGR), sx2 - sx1 - 16, sy2 - sc_y - 16)
        canvas[sc_y + 8:sc_y + 8 + s_img.shape[0], sx1 + 8:sx1 + 8 + s_img.shape[1]] = s_img

    # --- ALT SIRA: HATA GRAFIGI + VERI PANELI ---
    BOT_Y1, BOT_Y2 = 510, 690

    gx1, gy1, gx2, gy2 = 30, BOT_Y1, 800, BOT_Y2
    g_y = panel(canvas, gx1, gy1, gx2, gy2, "HATA GRAFIGI")
    plot_x1, plot_y1 = gx1 + 10, g_y + 10
    plot_x2, plot_y2 = gx2 - 10, gy2 - 10
    y_mid = (plot_y1 + plot_y2) // 2
    cv2.line(canvas, (plot_x1, y_mid), (plot_x2, y_mid), GRID_LINE, 1)
    n = len(error_history)
    if n > 1:
        step = (plot_x2 - plot_x1) / 80
        half_h = (plot_y2 - plot_y1) // 2 - 4
        for i in range(n - 1):
            y0 = int(np.clip(y_mid - error_history[i] * 0.12, plot_y1, plot_y2))
            y1v = int(np.clip(y_mid - error_history[i + 1] * 0.12, plot_y1, plot_y2))
            x0, x1v = int(plot_x1 + i * step), int(plot_x1 + (i + 1) * step)
            cv2.line(canvas, (x0, y0), (x1v, y1v), ACCENT, 2)

    dx1, dy1, dx2, dy2 = 820, BOT_Y1, 1250, BOT_Y2
    d_y = panel(canvas, dx1, dy1, dx2, dy2, "VERI / DURUM")
    cx0 = dx1 + 14
    cx1 = dx1 + (dx2 - dx1) // 2 + 6

    def row(text, x, y):
        cv2.putText(canvas, text, (x, y), cv2.FONT_HERSHEY_SIMPLEX, 0.45, TEXT_LIGHT, 1, cv2.LINE_AA)

    row(f"KP: {kp:.2f}", cx0, d_y + 22)
    row(f"KD: {kd:.2f}", cx1, d_y + 22)
    row(f"ERR: {int(smooth_error)}", cx0, d_y + 46)
    row(f"ROI U/A: %{roi_top_pct}/%{roi_bot_pct}", cx1, d_y + 46)
    row(f"FILTRE H: {err_alpha:.2f}", cx0, d_y + 70)
    row(f"FILTRE M: {motor_alpha:.2f}", cx1, d_y + 70)
    cv2.line(canvas, (dx1 + 10, d_y + 82), (dx2 - 10, d_y + 82), PANEL_EDGE, 1)

    cv2.putText(canvas, "L-PWM", (cx0, d_y + 100), cv2.FONT_HERSHEY_SIMPLEX, 0.4, TEXT_DIM, 1, cv2.LINE_AA)
    bar(canvas, cx0, d_y + 106, (dx2 - dx1) - 28, 14, l_pwm, ACCENT)
    cv2.putText(canvas, "R-PWM", (cx0, d_y + 132), cv2.FONT_HERSHEY_SIMPLEX, 0.4, TEXT_DIM, 1, cv2.LINE_AA)
    bar(canvas, cx0, d_y + 138, (dx2 - dx1) - 28, 14, r_pwm, ACCENT_R)

    # --- FOOTER (Kisayollar) ---
    cv2.rectangle(canvas, (0, 700), (CANVAS_W, CANVAS_H), HEADER_BG, -1)
    legend = "[F] Tam Ekran   [Q] Cikis   [1/2] Kp +/-   [5/6] V-Lim +/-   [7/8] ROI Ust +/-   [9/0] ROI Alt +/-"
    cv2.putText(canvas, legend, (30, 715), cv2.FONT_HERSHEY_SIMPLEX, 0.42, TEXT_DIM, 1, cv2.LINE_AA)

    cv2.imshow(MAIN_WIN, canvas)

    fps = 1.0 / max(time.time() - loop_start, 1e-6)

    key = cv2.waitKey(1) & 0xFF
    if key == ord('q'): 
        break
    elif key == ord('f'):
        fullscreen = not fullscreen
        cv2.setWindowProperty(MAIN_WIN, cv2.WND_PROP_FULLSCREEN,
                               cv2.WINDOW_FULLSCREEN if fullscreen else cv2.WINDOW_NORMAL)
    elif key == ord('1'): cv2.setTrackbarPos("Kp", CTRL_WIN, min(100, cv2.getTrackbarPos("Kp", CTRL_WIN) + 5))
    elif key == ord('2'): cv2.setTrackbarPos("Kp", CTRL_WIN, max(0, cv2.getTrackbarPos("Kp", CTRL_WIN) - 5))
    elif key == ord('5'): cv2.setTrackbarPos("V-Lim", CTRL_WIN, min(255, cv2.getTrackbarPos("V-Lim", CTRL_WIN) + 10))
    elif key == ord('6'): cv2.setTrackbarPos("V-Lim", CTRL_WIN, max(0, cv2.getTrackbarPos("V-Lim", CTRL_WIN) - 10))
    elif key == ord('7'): cv2.setTrackbarPos("ROI Ust %", CTRL_WIN, min(95, cv2.getTrackbarPos("ROI Ust %", CTRL_WIN) + 5))
    elif key == ord('8'): cv2.setTrackbarPos("ROI Ust %", CTRL_WIN, max(0, cv2.getTrackbarPos("ROI Ust %", CTRL_WIN) - 5))
    elif key == ord('9'): cv2.setTrackbarPos("ROI Alt %", CTRL_WIN, min(95, cv2.getTrackbarPos("ROI Alt %", CTRL_WIN) + 5))
    elif key == ord('0'): cv2.setTrackbarPos("ROI Alt %", CTRL_WIN, max(0, cv2.getTrackbarPos("ROI Alt %", CTRL_WIN) - 5))

# --- GÜVENLİ KAPANIŞ ---
# Program kapatılırken aracın fırlayıp gitmemesi için stop komutu gönderiyoruz.
if ser and ser.is_open:
    ser.write("0,0,0\n".encode('utf-8'))
    ser.close()

cap.release()
cv2.destroyAllWindows()