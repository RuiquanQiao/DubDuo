// DubDuo's window frame: the title bar is drawn by the page (web/window.js), everything else stays Windows' own.
// The window keeps its normal style, so moving, snapping, the shadow, round corners and the minimise animation are the
// system's; only the caption is taken out of the frame (WM_NCCALCSIZE). Compiled code rather than Python on purpose: every
// window message passes through here, and Python would hold up dragging whenever the server is busy (the GIL).
//
// Two invisible child windows lie above WebView2, which otherwise takes all mouse input:
//   top edge         resizing from the top (the other three edges are outside the page, Windows handles them)
//   maximise button  answers HTMAXBUTTON, which is what makes Windows 11 show the snap layouts on hover
//
// Build after a change: python scripts/build_frame.py   (C# 5: the compiler that ships with Windows)
using System;
using System.Collections.Generic;
using System.Drawing;
using System.Reflection;
using System.Runtime.InteropServices;
using System.Windows.Forms;

namespace DubDuo
{
    static class Win
    {
        public const int WM_SIZE = 0x5, WM_ACTIVATE = 0x6, WM_SETFOCUS = 0x7, WM_WINDOWPOSCHANGING = 0x46, WM_WINDOWPOSCHANGED = 0x47, WM_SETCURSOR = 0x20, WM_NCCALCSIZE = 0x83, WM_NCHITTEST = 0x84,
            WM_NCMOUSEMOVE = 0xA0, WM_NCLBUTTONDOWN = 0xA1, WM_NCLBUTTONUP = 0xA2, WM_NCLBUTTONDBLCLK = 0xA3, WM_NCRBUTTONUP = 0xA5,
            WM_NCMOUSELEAVE = 0x2A2, WM_SYSCOMMAND = 0x112, WM_CONTEXTMENU = 0x7B, WM_SYSMENU = 0x313, WM_DPICHANGED = 0x2E0, WM_EXITSIZEMOVE = 0x232, WM_GETTITLEBARINFOEX = 0x33F;
        public const int HTCAPTION = 2, HTMAXBUTTON = 9, HTTOP = 12, HTTOPLEFT = 13, HTTOPRIGHT = 14;
        public const int SC_SIZE = 0xF000, SC_MOVE = 0xF010, SC_MINIMIZE = 0xF020, SC_MAXIMIZE = 0xF030, SC_CLOSE = 0xF060, SC_RESTORE = 0xF120, SC_KEYMENU = 0xF100;
        public const uint SWP_NOSIZE = 1, SWP_NOMOVE = 2, SWP_NOZORDER = 4, SWP_NOACTIVATE = 0x10, SWP_FRAMECHANGED = 0x20, SWP_SHOWWINDOW = 0x40, SWP_HIDEWINDOW = 0x80;

        [StructLayout(LayoutKind.Sequential)] public struct RECT { public int Left, Top, Right, Bottom; }
        [StructLayout(LayoutKind.Sequential)] public struct POINT { public int X, Y; }
        [StructLayout(LayoutKind.Sequential)] public struct TRACKMOUSEEVENT { public int cbSize, dwFlags; public IntPtr hwndTrack; public int dwHoverTime; }
        [StructLayout(LayoutKind.Sequential)] public struct APPBARDATA { public int cbSize; public IntPtr hWnd; public int uCallbackMessage, uEdge; public RECT rc; public IntPtr lParam; }
        [StructLayout(LayoutKind.Sequential)] public struct MONITORINFO { public int cbSize; public RECT rcMonitor, rcWork; public int dwFlags; }

        [DllImport("user32.dll")] public static extern IntPtr SendMessage(IntPtr h, int msg, IntPtr w, IntPtr l);
        [DllImport("user32.dll")] public static extern bool PostMessage(IntPtr h, int msg, IntPtr w, IntPtr l);
        [DllImport("user32.dll")] public static extern bool SetWindowPos(IntPtr h, IntPtr after, int x, int y, int cx, int cy, uint flags);
        [DllImport("user32.dll")] public static extern bool GetClientRect(IntPtr h, out RECT r);
        [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr h, out RECT r);
        [DllImport("user32.dll")] public static extern bool ScreenToClient(IntPtr h, ref POINT p);
        [DllImport("user32.dll")] public static extern bool ClientToScreen(IntPtr h, ref POINT p);
        [DllImport("user32.dll")] public static extern bool IsZoomed(IntPtr h);
        [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr h);
        [DllImport("user32.dll")] public static extern int GetDpiForWindow(IntPtr h);
        [DllImport("user32.dll")] public static extern int GetSystemMetricsForDpi(int i, int dpi);
        [DllImport("user32.dll")] public static extern bool SetLayeredWindowAttributes(IntPtr h, int key, byte alpha, int flags);
        [DllImport("user32.dll")] public static extern bool TrackMouseEvent(ref TRACKMOUSEEVENT t);
        [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
        [DllImport("user32.dll")] public static extern IntPtr SetFocus(IntPtr h);
        [DllImport("user32.dll")] public static extern IntPtr MonitorFromWindow(IntPtr h, int flags);
        [DllImport("user32.dll")] public static extern bool GetMonitorInfo(IntPtr m, ref MONITORINFO i);
        [StructLayout(LayoutKind.Sequential)] public struct WINDOWPLACEMENT { public int length, flags, showCmd; public POINT min, max; public RECT normal; }
        [DllImport("user32.dll")] public static extern bool GetWindowPlacement(IntPtr h, ref WINDOWPLACEMENT p);
        [DllImport("user32.dll")] public static extern bool SetWindowPlacement(IntPtr h, ref WINDOWPLACEMENT p);
        [DllImport("user32.dll")] public static extern int GetWindowLong(IntPtr h, int i);
        [DllImport("user32.dll")] public static extern int SetWindowLong(IntPtr h, int i, int v);
        [DllImport("shell32.dll")] public static extern IntPtr SHAppBarMessage(int msg, ref APPBARDATA d);
    }

    /// <summary>An input-only child window: nothing is drawn, but it takes the mouse above WebView2.</summary>
    class Overlay : NativeWindow
    {
        readonly Frame frame;
        readonly bool max;  // the maximise button; otherwise the top edge
        bool hover, pressed;

        public Overlay(Frame f, IntPtr parent, bool isMax)
        {
            frame = f;
            max = isMax;
            CreateParams cp = new CreateParams();
            cp.Parent = parent;
            cp.Style = unchecked((int)0x44000000);     // WS_CHILD | WS_CLIPSIBLINGS
            cp.ExStyle = 0x00080000 | 0x00200000;      // WS_EX_LAYERED | WS_EX_NOREDIRECTIONBITMAP: no surface at all, so nothing to see
            CreateHandle(cp);
            Win.SetLayeredWindowAttributes(Handle, 0, 255, 2);
        }

        public void Place(int x, int y, int w, int h, bool show)
        {
            Win.SetWindowPos(Handle, IntPtr.Zero /* HWND_TOP: above WebView2 */, x, y, Math.Max(w, 0), Math.Max(h, 0),
                Win.SWP_NOACTIVATE | (show && w > 0 && h > 0 ? Win.SWP_SHOWWINDOW : Win.SWP_HIDEWINDOW));
        }

        void Say(bool h, bool p)
        {
            if (h == hover && p == pressed) return;
            hover = h;
            pressed = p;
            frame.Tell("max:" + (p ? "press" : h ? "hover" : "none"));
        }

        protected override void WndProc(ref Message m)
        {
            switch (m.Msg)
            {
                case Win.WM_NCHITTEST:
                    m.Result = (IntPtr)(max ? Win.HTMAXBUTTON : Edge(m.LParam));
                    return;
                case Win.WM_NCMOUSEMOVE:
                    if (max)
                    {
                        Win.TRACKMOUSEEVENT t = new Win.TRACKMOUSEEVENT();
                        t.cbSize = Marshal.SizeOf(t);
                        t.dwFlags = 0x12;  // TME_LEAVE | TME_NONCLIENT
                        t.hwndTrack = Handle;
                        Win.TrackMouseEvent(ref t);
                        Say(true, pressed && (Control.MouseButtons & MouseButtons.Left) != 0);
                    }
                    break;
                case Win.WM_NCMOUSELEAVE:
                    if (max) Say(false, false);
                    break;
                case Win.WM_NCLBUTTONDOWN:
                case Win.WM_NCLBUTTONDBLCLK:
                    if (max) Say(true, true);
                    else Win.SendMessage(frame.Handle, m.Msg, m.WParam, m.LParam);  // the window itself starts the resizing (double click: full height)
                    m.Result = IntPtr.Zero;
                    return;
                case Win.WM_NCLBUTTONUP:
                    if (max && pressed)
                    {
                        Say(false, false);
                        frame.Command("toggle");
                    }
                    m.Result = IntPtr.Zero;
                    return;
                case Win.WM_NCRBUTTONUP:
                    if (max) { frame.Menu(m.LParam); m.Result = IntPtr.Zero; return; }
                    break;
            }
            base.WndProc(ref m);
        }

        int Edge(IntPtr l)
        {
            Win.RECT r;
            Win.GetWindowRect(Handle, out r);
            int x = Frame.X(l), corner = 2 * (r.Bottom - r.Top);
            return x < r.Left + corner ? Win.HTTOPLEFT : x >= r.Right - corner ? Win.HTTOPRIGHT : Win.HTTOP;
        }
    }

    public class Frame : NativeWindow
    {
        readonly Form form;
        readonly Control web;
        object core;              // CoreWebView2, once it is ready (used by reflection: no build dependency on its version)
        MethodInfo post, asText;
        Overlay edge, button;
        // the page's maximise button in device pixels, measured from the right edge of the page
        int btnRight, btnTop, btnW, btnH;
        bool closed, byKeys, restoring;
        bool full;  // the window covers its screen, taskbar included, without any frame
        int styleBefore;
        Win.WINDOWPLACEMENT placeBefore;
        int shown;  // 0 normal, 1 minimised, 2 maximised

        public static int X(IntPtr l) { return (short)((long)l & 0xFFFF); }
        public static int Y(IntPtr l) { return (short)(((long)l >> 16) & 0xFFFF); }

        /// <summary>Call on the window's thread, before it is shown.</summary>
        public Frame(Form form, Control web)
        {
            this.form = form;
            this.web = web;
            FitScreen();
            AssignHandle(form.Handle);
            edge = new Overlay(this, Handle, false);
            button = new Overlay(this, Handle, true);
            Win.SetWindowPos(Handle, IntPtr.Zero, 0, 0, 0, 0, Win.SWP_NOSIZE | Win.SWP_NOMOVE | Win.SWP_NOZORDER | Win.SWP_NOACTIVATE | Win.SWP_FRAMECHANGED);
            Place();
        }

        /// <summary>The first size is made for a large screen; on a smaller one the window's lower part lay behind the taskbar.</summary>
        void FitScreen()
        {
            Rectangle a = Screen.FromControl(form).WorkingArea;
            Size s = form.Size;
            if (s.Width > a.Width || s.Height > a.Height)
                form.Size = new Size(Math.Min(s.Width, a.Width), Math.Min(s.Height, a.Height));
        }

        /// <summary>The browser is ready: messages from the page (window.js) and back.</summary>
        public void Connect(object coreWebView2)
        {
            core = coreWebView2;
            Type t = core.GetType();
            post = t.GetMethod("PostWebMessageAsString");
            EventInfo e = t.GetEvent("WebMessageReceived");
            e.AddEventHandler(core, Delegate.CreateDelegate(e.EventHandlerType, this, GetType().GetMethod("OnMessage")));
        }

        public void OnMessage(object sender, EventArgs e)
        {
            if (asText == null) asText = e.GetType().GetMethod("TryGetWebMessageAsString");
            string s;
            try { s = asText.Invoke(e, null) as string; }
            catch (TargetInvocationException) { return; }  // not a string: a message for pywebview
            if (s != null && s.StartsWith("frame:")) Command(s.Substring(6));
        }

        public void Tell(string s)
        {
            if (core == null || closed) return;
            try { post.Invoke(core, new object[] { "frame:" + s }); }
            catch (TargetInvocationException) { }  // the page is being replaced or the browser is gone
        }

        /// <summary>The colour behind the page, seen for a moment while the window grows.</summary>
        public void SetBack(string hex)
        {
            form.BeginInvoke((MethodInvoker)delegate
            {
                form.BackColor = ColorTranslator.FromHtml(hex);
            });
        }

        public void Command(string c)
        {
            if (c.StartsWith("button:"))
            {
                string[] p = c.Substring(7).Split(',');
                int r, t, w, h;
                if (p.Length == 4 && int.TryParse(p[0], out r) && int.TryParse(p[1], out t) && int.TryParse(p[2], out w) && int.TryParse(p[3], out h))
                {
                    btnRight = r; btnTop = t; btnW = w; btnH = h;
                    Place();
                }
                return;
            }
            if (c == "full:1" || c == "full:0")
            {
                bool on = c == "full:1";
                form.BeginInvoke((MethodInvoker)delegate { Full(on); });  // not inside the browser's event
                return;
            }
            int sc = 0;
            switch (c)
            {
                case "hello": if (full) Full(false);  // a new page is never full screen
                    Tell(Win.IsZoomed(Handle) ? "maximized" : "normal"); Tell(Win.GetForegroundWindow() == Handle ? "active" : "inactive"); return;
                case "min": sc = Win.SC_MINIMIZE; break;
                case "toggle": sc = Win.IsZoomed(Handle) ? Win.SC_RESTORE : Win.SC_MAXIMIZE; break;
                case "close": sc = Win.SC_CLOSE; break;
                case "move": sc = Win.SC_MOVE; break;
                case "size": sc = Win.SC_SIZE; break;
            }
            if (sc == Win.SC_MOVE || sc == Win.SC_SIZE)
            {
                byKeys = true;  // the arrow keys must reach the window itself, not the page
                Win.SetFocus(Handle);
            }
            // posted, not sent: closing or moving runs its own message loop and must not do so inside the browser's event
            if (sc != 0) Win.PostMessage(Handle, Win.WM_SYSCOMMAND, (IntPtr)sc, IntPtr.Zero);
        }

        /// <summary>Full screen and back, to the place, size or maximised state the window had.</summary>
        void Full(bool on)
        {
            if (on == full || closed) return;
            const int STYLE = -16, FRAME = 0x00CF0000;  // WS_OVERLAPPEDWINDOW
            if (on)
            {
                placeBefore.length = Marshal.SizeOf(placeBefore);
                Win.GetWindowPlacement(Handle, ref placeBefore);
                styleBefore = Win.GetWindowLong(Handle, STYLE);
                Win.MONITORINFO mi = new Win.MONITORINFO();
                mi.cbSize = Marshal.SizeOf(mi);
                Win.GetMonitorInfo(Win.MonitorFromWindow(Handle, 2), ref mi);
                full = true;
                Win.SetWindowLong(Handle, STYLE, styleBefore & ~FRAME);
                Win.RECT r = mi.rcMonitor;
                Win.SetWindowPos(Handle, IntPtr.Zero, r.Left, r.Top, r.Right - r.Left, r.Bottom - r.Top, Win.SWP_NOACTIVATE | Win.SWP_FRAMECHANGED);
            }
            else
            {
                full = false;
                Win.SetWindowLong(Handle, STYLE, styleBefore);
                Win.SetWindowPlacement(Handle, ref placeBefore);
                Win.SetWindowPos(Handle, IntPtr.Zero, 0, 0, 0, 0, Win.SWP_NOSIZE | Win.SWP_NOMOVE | Win.SWP_NOZORDER | Win.SWP_NOACTIVATE | Win.SWP_FRAMECHANGED);
            }
            Place();
        }

        /// <summary>The window menu, drawn by the page, at a point of the screen (IntPtr -1: under the logo).</summary>
        public void Menu(IntPtr at)
        {
            if ((long)at == -1) { Tell("menu"); return; }
            Win.POINT p = new Win.POINT();
            p.X = X(at);
            p.Y = Y(at);
            Win.ScreenToClient(web.Handle, ref p);
            Tell("menu:" + p.X + "," + p.Y);
        }

        void Place()
        {
            if (edge == null || button == null) return;
            Win.RECT r;
            Win.GetClientRect(Handle, out r);
            bool zoomed = Win.IsZoomed(Handle);
            int dpi = Win.GetDpiForWindow(Handle);
            button.Place(r.Right - btnRight - btnW, btnTop, btnW, btnH, !full);
            edge.Place(0, 0, r.Right, 5 * dpi / 96, !zoomed && !full);  // last = topmost: the top edge resizes across the buttons too, as in every window
        }

        static int Border(int dpi) { return Win.GetSystemMetricsForDpi(33, dpi) + Win.GetSystemMetricsForDpi(92, dpi); }  // SM_CYSIZEFRAME + SM_CXPADDEDBORDER

        protected override void WndProc(ref Message m)
        {
            switch (m.Msg)
            {
                case Win.WM_NCCALCSIZE:
                    if (full) { m.Result = IntPtr.Zero; return; }  // the page takes the whole window
                    if (m.WParam != IntPtr.Zero)
                    {
                        // the first RECT is the window; Windows takes its frame off all four sides, then the top is given back
                        int top = Marshal.ReadInt32(m.LParam, 4);
                        base.WndProc(ref m);
                        if (Win.IsZoomed(Handle))
                        {
                            top += Border(Win.GetDpiForWindow(Handle));  // a maximised window reaches beyond the screen by its border
                            LeaveTaskbarEdge(m.LParam, ref top);
                        }
                        Marshal.WriteInt32(m.LParam, 4, top);
                        m.Result = IntPtr.Zero;
                        return;
                    }
                    break;
                case Win.WM_SIZE:
                    base.WndProc(ref m);
                    Place();
                    if ((int)m.WParam != 1) Tell(Win.IsZoomed(Handle) ? "maximized" : "normal");
                    return;
                case Win.WM_WINDOWPOSCHANGED:
                    // Coming back to normal, WinForms sets the size again and adds the height of a title bar that is not
                    // there: the window grew by 45 px each time. Windows has already restored the right size.
                    int now = Win.IsIconic(Handle) ? 1 : Win.IsZoomed(Handle) ? 2 : 0;
                    bool outer = !restoring;
                    if (now == 0 && shown != 0) restoring = true;
                    shown = now;
                    try { base.WndProc(ref m); }
                    finally { if (outer) restoring = false; }
                    return;
                case Win.WM_WINDOWPOSCHANGING:
                    if (restoring)
                    {
                        int at = 2 * IntPtr.Size + 16;  // WINDOWPOS.flags, after two handles and four ints
                        Marshal.WriteInt32(m.LParam, at, Marshal.ReadInt32(m.LParam, at) | (int)(Win.SWP_NOSIZE | Win.SWP_NOMOVE));
                    }
                    break;
                case Win.WM_DPICHANGED:
                    base.WndProc(ref m);
                    Place();
                    return;
                case Win.WM_ACTIVATE:
                    base.WndProc(ref m);
                    Tell(((long)m.WParam & 0xFFFF) != 0 ? "active" : "inactive");
                    return;
                case Win.WM_SETFOCUS:
                    if (byKeys) return;  // WinForms would hand the focus straight back to the browser
                    break;
                case Win.WM_EXITSIZEMOVE:
                    base.WndProc(ref m);
                    if (byKeys) { byKeys = false; web.Focus(); }
                    return;
                case Win.WM_NCLBUTTONDOWN:
                    if ((int)m.WParam == Win.HTCAPTION) Tell("grab");
                    break;
                case Win.WM_NCRBUTTONUP:
                    if ((int)m.WParam == Win.HTCAPTION) { Menu(m.LParam); m.Result = IntPtr.Zero; return; }
                    break;
                case Win.WM_GETTITLEBARINFOEX:
                    base.WndProc(ref m);
                    if (btnW > 0) TellButtons(m.LParam);
                    return;
                case Win.WM_SYSMENU:  // right click on the taskbar button (Shift) and others: a menu at that point
                    if (core != null) { Menu(m.LParam); m.Result = IntPtr.Zero; return; }
                    break;
                case Win.WM_SYSCOMMAND:
                    if (((long)m.WParam & 0xFFF0) == Win.SC_KEYMENU && (long)m.LParam == ' ' && core != null)  // Alt+Space
                    {
                        Menu((IntPtr)(-1));
                        m.Result = IntPtr.Zero;
                        return;
                    }
                    break;
                case 0x82:  // WM_NCDESTROY
                    closed = true;
                    break;
            }
            base.WndProc(ref m);
        }

        /// <summary>Windows asks where the title bar and its buttons are, and hangs the snap layouts on the answer. Its own
        /// answer comes from the caption that is no longer there: a maximise button one pixel high (no layouts, 2026-12-29).</summary>
        void TellButtons(IntPtr info)
        {
            Win.RECT c;
            Win.GetClientRect(Handle, out c);
            Win.POINT o = new Win.POINT();
            Win.ClientToScreen(Handle, ref o);
            int left = o.X + c.Right - btnRight - btnW, top = o.Y + btnTop, bottom = top + btnH;
            // TITLEBARINFOEX: size, bar, 6 states, 6 rectangles (0 bar, 2 minimise, 3 maximise, 5 close)
            Rect(info, 4, o.X, o.Y, o.X + c.Right, bottom);
            Rect(info, 44 + 2 * 16, left - btnW, top, left, bottom);
            Rect(info, 44 + 3 * 16, left, top, left + btnW, bottom);
            Rect(info, 44 + 5 * 16, left + btnW, top, left + 2 * btnW, bottom);
        }

        static void Rect(IntPtr p, int at, int l, int t, int r, int b)
        {
            Marshal.WriteInt32(p, at, l);
            Marshal.WriteInt32(p, at + 4, t);
            Marshal.WriteInt32(p, at + 8, r);
            Marshal.WriteInt32(p, at + 12, b);
        }

        /// <summary>An automatically hidden taskbar appears when the mouse touches its screen edge: a maximised window
        /// must leave one pixel there.</summary>
        void LeaveTaskbarEdge(IntPtr rects, ref int top)
        {
            Win.APPBARDATA d = new Win.APPBARDATA();
            d.cbSize = Marshal.SizeOf(d);
            if (((long)Win.SHAppBarMessage(4 /* ABM_GETSTATE */, ref d) & 1) == 0) return;
            Win.MONITORINFO mi = new Win.MONITORINFO();
            mi.cbSize = Marshal.SizeOf(mi);
            Win.GetMonitorInfo(Win.MonitorFromWindow(Handle, 2), ref mi);
            for (int side = 0; side < 4; side++)  // left, top, right, bottom
            {
                d.uEdge = side;
                d.rc = mi.rcMonitor;
                if (Win.SHAppBarMessage(11 /* ABM_GETAUTOHIDEBAREX */, ref d) == IntPtr.Zero) continue;
                if (side == 1) top++;
                else
                {
                    int v = Marshal.ReadInt32(rects, side * 4);
                    Marshal.WriteInt32(rects, side * 4, side == 0 ? v + 1 : v - 1);
                }
            }
        }
    }
}
