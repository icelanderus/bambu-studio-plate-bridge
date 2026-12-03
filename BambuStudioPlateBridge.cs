using System;
using System.IO;
using System.Linq;
using System.Text;
using System.Text.RegularExpressions;
using System.Collections.Generic;
using System.Diagnostics;
using System.Management;
using System.Runtime.InteropServices;
using System.Threading;
using System.Threading.Tasks;
using System.Web.Script.Serialization;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Controls.Primitives;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Media.Effects;
using System.Windows.Media.Imaging;
using System.Windows.Interop;
using System.Windows.Threading;
using Forms = System.Windows.Forms;
using Drawing = System.Drawing;

public class BambuPlateBridge : Window
{
    [StructLayout(LayoutKind.Sequential)]
    public struct RECT { public int Left, Top, Right, Bottom; }

    public delegate bool EnumWindowsProc(IntPtr hWnd, IntPtr lParam);

    [DllImport("user32.dll")] public static extern IntPtr GetForegroundWindow();
    [DllImport("user32.dll")] public static extern uint GetWindowThreadProcessId(IntPtr hWnd, out uint lpdwProcessId);
    [DllImport("user32.dll", CharSet = CharSet.Auto)] public static extern int GetWindowText(IntPtr hWnd, StringBuilder lpString, int nMaxCount);
    [DllImport("user32.dll", CharSet = CharSet.Auto)] public static extern int GetClassName(IntPtr hWnd, StringBuilder lpClassName, int nMaxCount);
    [DllImport("user32.dll")] public static extern int GetDlgCtrlID(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern IntPtr GetParent(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool GetWindowRect(IntPtr hWnd, out RECT lpRect);
    [DllImport("user32.dll")] public static extern bool IsWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool IsWindowVisible(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool IsWindowEnabled(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool IsIconic(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool ShowWindow(IntPtr hWnd, int nCmdShow);
    [DllImport("user32.dll")] public static extern bool SetForegroundWindow(IntPtr hWnd);
    [DllImport("user32.dll")] public static extern bool EnumWindows(EnumWindowsProc lpEnumFunc, IntPtr lParam);
    [DllImport("user32.dll")] public static extern bool EnumChildWindows(IntPtr hWndParent, EnumWindowsProc lpEnumFunc, IntPtr lParam);
    [DllImport("user32.dll", SetLastError = true)] public static extern bool PostMessage(IntPtr hWnd, uint Msg, IntPtr wParam, IntPtr lParam);
    [DllImport("user32.dll")] public static extern IntPtr SendMessage(IntPtr hWnd, uint Msg, IntPtr wParam, IntPtr lParam);
    [DllImport("user32.dll", CharSet = CharSet.Auto)] public static extern IntPtr SendMessage(IntPtr hWnd, uint Msg, IntPtr wParam, string lParam);
    [DllImport("user32.dll")] public static extern void keybd_event(byte bVk, byte bScan, uint dwFlags, UIntPtr dwExtraInfo);
    [DllImport("user32.dll")] public static extern uint MapVirtualKey(uint uCode, uint uMapType);
    [DllImport("kernel32.dll", SetLastError = true)] public static extern IntPtr OpenProcess(uint dwDesiredAccess, bool bInheritHandle, uint dwProcessId);
    [DllImport("kernel32.dll", SetLastError = true)] public static extern bool CloseHandle(IntPtr hObject);
    [DllImport("advapi32.dll", SetLastError = true)] public static extern bool OpenProcessToken(IntPtr ProcessHandle, uint DesiredAccess, out IntPtr TokenHandle);
    [DllImport("advapi32.dll", SetLastError = true)] public static extern bool GetTokenInformation(IntPtr TokenHandle, int TokenInformationClass, IntPtr TokenInformation, int TokenInformationLength, out int ReturnLength);

    private const uint PROCESS_QUERY_LIMITED_INFORMATION = 0x1000;
    private const uint TOKEN_QUERY = 0x0008;
    private const int TokenElevation = 20;

    private const uint WM_CLOSE = 0x0010;
    private const uint EM_SETSEL = 0x00B1;
    private const uint EM_REPLACESEL = 0x00C2;
    private const uint BM_CLICK = 0x00F5;
    private const int SW_RESTORE = 9;
    private const byte VK_CONTROL = 0x11;
    private const byte VK_O = 0x4F;
    private const byte VK_S = 0x53;
    private const uint KEYEVENTF_KEYUP = 0x0002;

    private static readonly string BaseDir = Path.GetDirectoryName(Process.GetCurrentProcess().MainModule.FileName);
    private static readonly string EnginePy = Path.Combine(BaseDir, "plate_engine.py");
    private static readonly string AboutTxt = Path.Combine(BaseDir, "About.txt");
    private static readonly string ReadmeMd = Path.Combine(BaseDir, "README.md");
    private const string AuthorMakerWorldUrl = "https://makerworld.com/en/@LLiyaTsiprio";
    private const string AuthorLinkedInUrl = "https://www.linkedin.com/in/ilya-tsuprun/";
    private static readonly string WorkDir = Path.Combine(Path.GetTempPath(), "BambuPlateBridge");
    private static readonly string Clip3mf = Path.Combine(WorkDir, "clipboard_plate.3mf");
    private static readonly string ThumbsDir = Path.Combine(WorkDir, "thumbs");
    private static readonly string BackupDir = Path.Combine(WorkDir, "backups");
    private static readonly string LogFile = Path.Combine(WorkDir, "bridge.log");
    private static readonly string BambuExe = @"C:\Program Files\Bambu Studio\bambu-studio.exe";
    private static readonly string BambuConf = Path.Combine(
        Environment.GetFolderPath(Environment.SpecialFolder.ApplicationData),
        @"BambuStudio\BambuStudio.conf"
    );

    private DispatcherTimer trackTimer;
    private DispatcherTimer toastTimer;
    private DispatcherTimer loadingTimer;
    private Stopwatch loadingStopwatch;
    private Forms.NotifyIcon trayIcon;

    private IntPtr currentBambuHwnd = IntPtr.Zero;
    private uint currentBambuPid = 0;
    private string currentBambuTitle = "";
    private IntPtr selfHwnd = IntPtr.Zero;

    private Button btnCopy;
    private Button btnPaste;
    private Button btnClear;
    private TextBlock toastText;
    private Border toastBorder;
    private Border loadingBorder;
    private TextBlock loadingStepText;
    private TextBlock loadingElapsedText;
    private TextBlock loadingHintText;
    private Canvas loadingTrackCanvas;
    private Border loadingFillBar;
    private Border loadingPulseBar;
    private double loadingTargetProgress = 0.0;
    private double loadingDisplayProgress = 0.0;
    private double loadingPulsePhase = 0.0;
    private double loadingLargeFileMb = 0.0;
    private const double LoadingTrackWidth = 244.0;
    private Popup platePickerPopup;
    private WrapPanel platePickerPanel;
    private TextBlock pickerHeader;

    private bool hasClipboard = false;
    private int copiedPlateNum = 0;
    private int copiedObjectCount = 0;
    private string copiedSourceName = "";
    private bool isBusy = false;
    private bool pickerOpen = false;
    private bool isDragging = false;
    private double offsetFromRight = 170;
    private double offsetFromTop = 44;

    public BambuPlateBridge()
    {
        Directory.CreateDirectory(WorkDir);
        Directory.CreateDirectory(ThumbsDir);
        Directory.CreateDirectory(BackupDir);

        this.Title = "Bambu Studio Plate Bridge";
        this.WindowStyle = WindowStyle.None;
        this.AllowsTransparency = true;
        this.Background = Brushes.Transparent;
        this.Topmost = true;
        this.ShowInTaskbar = false;
        this.SizeToContent = SizeToContent.WidthAndHeight;
        this.ResizeMode = ResizeMode.NoResize;
        this.ShowActivated = false;

        BuildUI();
        SetupTrayIcon();

        selfHwnd = new WindowInteropHelper(this).EnsureHandle();
        if (File.Exists(Clip3mf))
        {
            hasClipboard = true;
            UpdatePasteButtonVisual();
        }
        StartTracking();
    }

    private void BuildUI()
    {
        var root = new StackPanel { Orientation = Orientation.Vertical };

        var pill = new Border
        {
            Background = new SolidColorBrush(Color.FromArgb(242, 34, 35, 38)),
            BorderBrush = new SolidColorBrush(Color.FromRgb(64, 67, 74)),
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(8),
            Padding = new Thickness(6, 4, 6, 4),
            HorizontalAlignment = HorizontalAlignment.Right,
            Effect = new DropShadowEffect { Color = Colors.Black, BlurRadius = 12, ShadowDepth = 2, Opacity = 0.55 }
        };

        var row = new StackPanel { Orientation = Orientation.Horizontal, VerticalAlignment = VerticalAlignment.Center };

        // Subtle drag handle
        var grip = new TextBlock
        {
            Text = "⋮⋮",
            Foreground = new SolidColorBrush(Color.FromRgb(115, 120, 130)),
            FontSize = 12,
            VerticalAlignment = VerticalAlignment.Center,
            Margin = new Thickness(2, 0, 6, 0),
            Cursor = Cursors.SizeAll,
            ToolTip = "Drag to reposition toolbar"
        };
        grip.MouseLeftButtonDown += (s, e) => {
            if (e.LeftButton == MouseButtonState.Pressed)
            {
                isDragging = true;
                if (trackTimer != null) trackTimer.Stop();
                try
                {
                    this.DragMove();
                }
                catch {}
                finally
                {
                    if (currentBambuHwnd != IntPtr.Zero)
                    {
                        RECT r;
                        if (GetWindowRect(currentBambuHwnd, out r))
                        {
                            double dpi = GetDpiScale();
                            double winRight = r.Right / dpi;
                            double winTop = r.Top / dpi;
                            offsetFromRight = Math.Max(10, winRight - (this.Left + this.ActualWidth));
                            offsetFromTop = Math.Max(4, this.Top - winTop);
                        }
                    }
                    isDragging = false;
                    if (trackTimer != null) trackTimer.Start();
                }
            }
        };
        row.Children.Add(grip);

        btnCopy = CreatePillButton("Copy Plate", "#2F3238", "#3F434B", "#FFFFFF");
        btnCopy.Margin = new Thickness(0, 0, 5, 0);
        btnCopy.Click += OnCopyPlateClick;
        row.Children.Add(btnCopy);

        btnPaste = CreatePillButton("Paste Plate", "#282A2F", "#383B42", "#9A9FA8");
        btnPaste.Margin = new Thickness(0, 0, 5, 0);
        btnPaste.Click += OnPastePlateClick;
        row.Children.Add(btnPaste);

        btnClear = CreatePillButton("Clear", "#282A2F", "#4A2E32", "#9A9FA8");
        btnClear.ToolTip = "Clear plate clipboard and temp cache";
        btnClear.Click += (s, e) => {
            if (isBusy) return;
            ClearClipboardAndCache(true);
            if (currentBambuHwnd != IntPtr.Zero) SetForegroundWindow(currentBambuHwnd);
        };
        row.Children.Add(btnClear);

        pill.Child = row;
        root.Children.Add(pill);

        // Status Toast under pill
        toastBorder = new Border
        {
            Background = new SolidColorBrush(Color.FromArgb(238, 22, 24, 28)),
            BorderBrush = new SolidColorBrush(Color.FromRgb(0, 174, 66)),
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(6),
            Padding = new Thickness(10, 5, 10, 5),
            Margin = new Thickness(0, 5, 0, 0),
            HorizontalAlignment = HorizontalAlignment.Right,
            Visibility = Visibility.Collapsed
        };
        toastText = new TextBlock
        {
            Foreground = Brushes.White,
            FontFamily = new FontFamily("Segoe UI"),
            FontSize = 12,
            Text = ""
        };
        toastBorder.Child = toastText;
        root.Children.Add(toastBorder);

        // Live Loading Progress Panel under pill (stays visible during entire Copy/Paste)
        loadingBorder = new Border
        {
            Background = new SolidColorBrush(Color.FromArgb(244, 24, 26, 30)),
            BorderBrush = new SolidColorBrush(Color.FromRgb(0, 174, 66)),
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(7),
            Padding = new Thickness(10, 7, 10, 8),
            Margin = new Thickness(0, 5, 0, 0),
            Width = LoadingTrackWidth + 22,
            HorizontalAlignment = HorizontalAlignment.Right,
            Visibility = Visibility.Collapsed,
            Effect = new DropShadowEffect { Color = Colors.Black, BlurRadius = 12, ShadowDepth = 2, Opacity = 0.55 }
        };

        var loadingStack = new StackPanel { Orientation = Orientation.Vertical };

        var loadingTopRow = new DockPanel { LastChildFill = true, Margin = new Thickness(0, 0, 0, 6) };
        loadingElapsedText = new TextBlock
        {
            Foreground = new SolidColorBrush(Color.FromRgb(154, 162, 174)),
            FontFamily = new FontFamily("Segoe UI"),
            FontSize = 11,
            VerticalAlignment = VerticalAlignment.Center,
            Margin = new Thickness(8, 0, 0, 0),
            Text = "0.0s"
        };
        DockPanel.SetDock(loadingElapsedText, Dock.Right);
        loadingTopRow.Children.Add(loadingElapsedText);

        loadingStepText = new TextBlock
        {
            Foreground = Brushes.White,
            FontFamily = new FontFamily("Segoe UI"),
            FontSize = 11.5,
            FontWeight = FontWeights.SemiBold,
            TextTrimming = TextTrimming.CharacterEllipsis,
            VerticalAlignment = VerticalAlignment.Center,
            Text = "Working..."
        };
        loadingTopRow.Children.Add(loadingStepText);
        loadingStack.Children.Add(loadingTopRow);

        var trackBorder = new Border
        {
            Width = LoadingTrackWidth,
            Height = 6,
            Background = new SolidColorBrush(Color.FromRgb(44, 47, 54)),
            CornerRadius = new CornerRadius(3),
            ClipToBounds = true
        };
        loadingTrackCanvas = new Canvas
        {
            Width = LoadingTrackWidth,
            Height = 6,
            ClipToBounds = true
        };
        loadingFillBar = new Border
        {
            Width = 24,
            Height = 6,
            CornerRadius = new CornerRadius(3),
            Background = new LinearGradientBrush(
                Color.FromRgb(0, 152, 58),
                Color.FromRgb(0, 206, 82),
                0)
        };
        Canvas.SetLeft(loadingFillBar, 0);
        Canvas.SetTop(loadingFillBar, 0);
        loadingTrackCanvas.Children.Add(loadingFillBar);

        loadingPulseBar = new Border
        {
            Width = 56,
            Height = 6,
            CornerRadius = new CornerRadius(3),
            Background = new LinearGradientBrush(
                new GradientStopCollection
                {
                    new GradientStop(Color.FromArgb(0, 145, 255, 185), 0.0),
                    new GradientStop(Color.FromArgb(200, 145, 255, 185), 0.5),
                    new GradientStop(Color.FromArgb(0, 145, 255, 185), 1.0)
                }, 0)
        };
        Canvas.SetLeft(loadingPulseBar, -56);
        Canvas.SetTop(loadingPulseBar, 0);
        loadingTrackCanvas.Children.Add(loadingPulseBar);

        trackBorder.Child = loadingTrackCanvas;
        loadingStack.Children.Add(trackBorder);

        loadingHintText = new TextBlock
        {
            Foreground = new SolidColorBrush(Color.FromRgb(226, 184, 92)),
            FontFamily = new FontFamily("Segoe UI"),
            FontSize = 10.5,
            Margin = new Thickness(0, 5, 0, 0),
            TextWrapping = TextWrapping.Wrap,
            Visibility = Visibility.Collapsed,
            Text = ""
        };
        loadingStack.Children.Add(loadingHintText);

        loadingBorder.Child = loadingStack;
        root.Children.Add(loadingBorder);

        // Visual Plate Picker Popup (for multi-plate projects)
        platePickerPopup = new Popup
        {
            PlacementTarget = pill,
            Placement = PlacementMode.Bottom,
            HorizontalOffset = -120,
            VerticalOffset = 6,
            StaysOpen = false,
            AllowsTransparency = true
        };
        platePickerPopup.Closed += (s, e) => { pickerOpen = false; };

        var popupBorder = new Border
        {
            Background = new SolidColorBrush(Color.FromArgb(248, 28, 29, 32)),
            BorderBrush = new SolidColorBrush(Color.FromRgb(72, 76, 84)),
            BorderThickness = new Thickness(1),
            CornerRadius = new CornerRadius(10),
            Padding = new Thickness(12),
            MaxWidth = 560,
            MaxHeight = 460,
            Effect = new DropShadowEffect { Color = Colors.Black, BlurRadius = 18, ShadowDepth = 4, Opacity = 0.7 }
        };

        var popStack = new StackPanel { Orientation = Orientation.Vertical };
        pickerHeader = new TextBlock
        {
            Text = "Select Plate to Copy",
            Foreground = Brushes.White,
            FontFamily = new FontFamily("Segoe UI"),
            FontSize = 13,
            FontWeight = FontWeights.SemiBold,
            Margin = new Thickness(2, 0, 2, 10)
        };
        popStack.Children.Add(pickerHeader);

        var scroll = new ScrollViewer
        {
            VerticalScrollBarVisibility = ScrollBarVisibility.Auto,
            MaxHeight = 390
        };
        platePickerPanel = new WrapPanel { Orientation = Orientation.Horizontal };
        scroll.Content = platePickerPanel;
        popStack.Children.Add(scroll);
        popupBorder.Child = popStack;
        platePickerPopup.Child = popupBorder;

        this.Content = root;

        toastTimer = new DispatcherTimer { Interval = TimeSpan.FromSeconds(3.5) };
        toastTimer.Tick += (s, e) => {
            toastTimer.Stop();
            toastBorder.Visibility = Visibility.Collapsed;
        };

        loadingStopwatch = new Stopwatch();
        loadingTimer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(40) };
        loadingTimer.Tick += OnLoadingTick;
    }

    private Button CreatePillButton(string text, string bgHex, string hoverHex, string fgHex)
    {
        var bg = (Brush)new BrushConverter().ConvertFromString(bgHex);
        var hover = (Brush)new BrushConverter().ConvertFromString(hoverHex);
        var fg = (Brush)new BrushConverter().ConvertFromString(fgHex);

        var btn = new Button
        {
            Content = text,
            Foreground = fg,
            Background = bg,
            BorderThickness = new Thickness(0),
            Padding = new Thickness(10, 4, 10, 4),
            FontFamily = new FontFamily("Segoe UI"),
            FontSize = 12,
            FontWeight = FontWeights.SemiBold,
            Cursor = Cursors.Hand
        };

        var tpl = new ControlTemplate(typeof(Button));
        var bd = new FrameworkElementFactory(typeof(Border));
        bd.Name = "bd";
        bd.SetValue(Border.BackgroundProperty, new TemplateBindingExtension(Button.BackgroundProperty));
        bd.SetValue(Border.CornerRadiusProperty, new CornerRadius(5));
        bd.SetValue(Border.PaddingProperty, new TemplateBindingExtension(Button.PaddingProperty));
        var cp = new FrameworkElementFactory(typeof(ContentPresenter));
        cp.SetValue(ContentPresenter.HorizontalAlignmentProperty, HorizontalAlignment.Center);
        cp.SetValue(ContentPresenter.VerticalAlignmentProperty, VerticalAlignment.Center);
        bd.AppendChild(cp);
        tpl.VisualTree = bd;

        var hoverTrig = new Trigger { Property = UIElement.IsMouseOverProperty, Value = true };
        hoverTrig.Setters.Add(new Setter(Border.BackgroundProperty, hover, "bd"));
        tpl.Triggers.Add(hoverTrig);

        btn.Template = tpl;
        return btn;
    }

    private void ClearClipboardAndCache(bool showFeedback)
    {
        if (platePickerPopup != null && platePickerPopup.IsOpen)
        {
            platePickerPopup.IsOpen = false;
            pickerOpen = false;
        }
        try { if (File.Exists(Clip3mf)) File.Delete(Clip3mf); } catch {}
        try
        {
            if (Directory.Exists(ThumbsDir))
            {
                foreach (var f in Directory.GetFiles(ThumbsDir, "*.png"))
                {
                    try { File.Delete(f); } catch {}
                }
            }
        }
        catch {}

        hasClipboard = false;
        copiedPlateNum = 0;
        copiedObjectCount = 0;
        copiedSourceName = "";
        UpdatePasteButtonVisual();
        if (showFeedback)
            ShowToast("Clipboard & cache cleared", false);
    }

    private void UpdatePasteButtonVisual()
    {
        if (hasClipboard)
        {
            btnPaste.Background = new SolidColorBrush(Color.FromRgb(0, 152, 58));
            btnPaste.Foreground = Brushes.White;
            btnPaste.Content = copiedPlateNum > 0
                ? string.Format("Paste Plate {0} ({1})", copiedPlateNum, copiedObjectCount)
                : "Paste Plate";
            if (btnClear != null)
                btnClear.Foreground = new SolidColorBrush(Color.FromRgb(225, 228, 234));
        }
        else
        {
            btnPaste.Background = new SolidColorBrush(Color.FromRgb(40, 42, 47));
            btnPaste.Foreground = new SolidColorBrush(Color.FromRgb(154, 159, 168));
            btnPaste.Content = "Paste Plate";
            if (btnClear != null)
                btnClear.Foreground = new SolidColorBrush(Color.FromRgb(135, 140, 150));
        }
    }

    private void ShowToast(string msg, bool isError)
    {
        if (loadingBorder != null)
            loadingBorder.Visibility = Visibility.Collapsed;
        toastBorder.BorderBrush = isError
            ? new SolidColorBrush(Color.FromRgb(220, 68, 68))
            : new SolidColorBrush(Color.FromRgb(0, 174, 66));
        toastText.Text = msg;
        toastBorder.Visibility = Visibility.Visible;
        toastTimer.Stop();
        toastTimer.Start();
    }

    private static long GetFileSizeBytes(string path)
    {
        try
        {
            if (!string.IsNullOrEmpty(path) && File.Exists(path))
                return new FileInfo(path).Length;
        }
        catch {}
        return 0;
    }

    private void SetToolbarBusyVisual(bool busy)
    {
        if (btnCopy != null)
        {
            btnCopy.IsEnabled = !busy;
            btnCopy.Opacity = busy ? 0.55 : 1.0;
        }
        if (btnPaste != null)
        {
            btnPaste.IsEnabled = !busy;
            btnPaste.Opacity = busy ? 0.55 : 1.0;
        }
        if (btnClear != null)
        {
            btnClear.IsEnabled = !busy;
            btnClear.Opacity = busy ? 0.55 : 1.0;
        }
        this.Cursor = busy ? Cursors.Wait : Cursors.Arrow;
    }

    private void StartLoading(string step, double initialProgress, long fileBytes = 0)
    {
        toastTimer.Stop();
        toastBorder.Visibility = Visibility.Collapsed;

        loadingLargeFileMb = fileBytes > 0 ? (fileBytes / (1024.0 * 1024.0)) : 0.0;
        loadingTargetProgress = Math.Max(0.08, Math.Min(0.95, initialProgress));
        loadingDisplayProgress = Math.Max(0.06, loadingTargetProgress * 0.5);
        loadingPulsePhase = 0.0;
        loadingStepText.Text = step;
        loadingElapsedText.Text = "0.0s";
        UpdateLoadingHint(0.0);

        loadingFillBar.Width = Math.Max(14.0, LoadingTrackWidth * loadingDisplayProgress);
        Canvas.SetLeft(loadingPulseBar, -56);
        loadingBorder.Visibility = Visibility.Visible;
        SetToolbarBusyVisual(true);

        loadingStopwatch.Restart();
        loadingTimer.Start();
    }

    private void UpdateLoading(string step, double progress, long fileBytes = -1)
    {
        if (fileBytes >= 0)
            loadingLargeFileMb = fileBytes / (1024.0 * 1024.0);
        if (!string.IsNullOrEmpty(step))
            loadingStepText.Text = step;
        loadingTargetProgress = Math.Max(loadingTargetProgress, Math.Min(0.98, progress));
        UpdateLoadingHint(loadingStopwatch.IsRunning ? loadingStopwatch.Elapsed.TotalSeconds : 0.0);
    }

    private void StopLoading()
    {
        if (loadingTimer != null) loadingTimer.Stop();
        if (loadingStopwatch != null) loadingStopwatch.Stop();
        if (loadingBorder != null) loadingBorder.Visibility = Visibility.Collapsed;
        SetToolbarBusyVisual(false);
    }

    private void UpdateLoadingHint(double elapsedSec)
    {
        if (loadingLargeFileMb >= 25.0)
        {
            loadingHintText.Text = string.Format(
                "Large project ({0:0} MB) — hang tight, processing...",
                loadingLargeFileMb);
            loadingHintText.Visibility = Visibility.Visible;
        }
        else if (elapsedSec >= 2.5)
        {
            loadingHintText.Text = "Still working — Bambu Studio is updating the project...";
            loadingHintText.Visibility = Visibility.Visible;
        }
        else
        {
            loadingHintText.Visibility = Visibility.Collapsed;
        }
    }

    private void OnLoadingTick(object sender, EventArgs e)
    {
        double sec = loadingStopwatch.Elapsed.TotalSeconds;
        loadingElapsedText.Text = sec < 10.0
            ? string.Format("{0:0.0}s", sec)
            : string.Format("{0:0}s", Math.Floor(sec));

        // Smoothly ease toward target progress, plus subtle forward creep so it never looks stalled
        double creepTarget = Math.Min(0.95, loadingTargetProgress + Math.Min(0.12, sec * 0.015));
        if (loadingDisplayProgress < creepTarget)
            loadingDisplayProgress += (creepTarget - loadingDisplayProgress) * 0.14;
        loadingFillBar.Width = Math.Max(14.0, LoadingTrackWidth * Math.Min(1.0, loadingDisplayProgress));

        // Continuous animated green shimmer sweeping smoothly across the bar
        loadingPulsePhase = (loadingPulsePhase + 0.032) % 1.0;
        double pulseX = -56.0 + loadingPulsePhase * (LoadingTrackWidth + 56.0);
        Canvas.SetLeft(loadingPulseBar, pulseX);

        UpdateLoadingHint(sec);
    }

    private double GetDpiScale()
    {
        var src = PresentationSource.FromVisual(this);
        if (src != null && src.CompositionTarget != null)
            return src.CompositionTarget.TransformToDevice.M11;
        return 1.0;
    }

    private void StartTracking()
    {
        trackTimer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(140) };
        trackTimer.Tick += OnTrackTick;
        trackTimer.Start();
    }

    private void OnTrackTick(object sender, EventArgs e)
    {
        if (pickerOpen || isBusy || isDragging) return;

        IntPtr fg = GetForegroundWindow();
        if (fg == IntPtr.Zero) return;

        // If our own overlay window is active, keep staying attached to last Bambu window
        if (fg == selfHwnd)
        {
            if (currentBambuHwnd != IntPtr.Zero && IsWindow(currentBambuHwnd) && !IsIconic(currentBambuHwnd))
            {
                PositionOver(currentBambuHwnd);
                return;
            }
        }

        uint pid;
        GetWindowThreadProcessId(fg, out pid);
        string procName = "";
        try { procName = Process.GetProcessById((int)pid).ProcessName.ToLowerInvariant(); } catch {}

        if (procName == "bambu-studio")
        {
            var sb = new StringBuilder(512);
            GetWindowText(fg, sb, 512);
            string title = sb.ToString();

            // Only attach to real Bambu Studio main windows (ignore small modal dialogs)
            RECT r;
            if (GetWindowRect(fg, out r) && (r.Right - r.Left) > 650 && (r.Bottom - r.Top) > 450 && title.IndexOf("Bambu", StringComparison.OrdinalIgnoreCase) >= 0)
            {
                currentBambuHwnd = fg;
                currentBambuPid = pid;
                currentBambuTitle = title;
                if (this.Visibility != Visibility.Visible) this.Show();
                PositionOver(fg);
                return;
            }
        }

        // Hide automatically when Bambu Studio is not focused
        if (this.Visibility == Visibility.Visible)
        {
            this.Hide();
        }
    }

    private void PositionOver(IntPtr hwnd)
    {
        RECT r;
        if (!GetWindowRect(hwnd, out r)) return;
        double dpi = GetDpiScale();
        double winRight = r.Right / dpi;
        double winTop = r.Top / dpi;
        double w = this.ActualWidth > 10 ? this.ActualWidth : 210;
        double targetLeft = winRight - w - offsetFromRight;
        double targetTop = winTop + offsetFromTop;
        if (Math.Abs(this.Left - targetLeft) > 0.5) this.Left = targetLeft;
        if (Math.Abs(this.Top - targetTop) > 0.5) this.Top = targetTop;
    }

    private static string GetWindowTitleText(IntPtr hwnd)
    {
        var sb = new StringBuilder(512);
        GetWindowText(hwnd, sb, 512);
        return sb.ToString();
    }

    private static bool IsWindowDirty(IntPtr hwnd)
    {
        return GetWindowTitleText(hwnd).TrimStart().StartsWith("*");
    }

    private static string ExtractProjectTitle(string windowTitle)
    {
        // Window title formats:
        // "* claude-screen-pal - BambuStudio"
        // "no stringing TPU v2 - BambuStudio"
        // "* Untitled - BambuStudio"
        string clean = (windowTitle ?? "").Trim();
        if (clean.StartsWith("*")) clean = clean.Substring(1).TrimStart();
        int idx = clean.LastIndexOf(" - Bambu", StringComparison.OrdinalIgnoreCase);
        if (idx > 0) clean = clean.Substring(0, idx).Trim();
        return clean;
    }

    private static bool IsUntitledTitle(string cleanTitle)
    {
        return string.IsNullOrEmpty(cleanTitle) ||
               cleanTitle.Equals("Untitled", StringComparison.OrdinalIgnoreCase);
    }

    private static string NormalizeCandidate3mfPath(string rawPath)
    {
        if (string.IsNullOrWhiteSpace(rawPath)) return null;
        string p = rawPath.Trim().Trim('"').Replace('/', '\\');
        if (!p.EndsWith(".3mf", StringComparison.OrdinalIgnoreCase)) return null;
        try { return Path.GetFullPath(p); } catch { return p; }
    }

    private static bool MatchesExpected3mf(string candidatePath, string expectedBaseName)
    {
        string p = NormalizeCandidate3mfPath(candidatePath);
        if (string.IsNullOrEmpty(p) || !File.Exists(p)) return false;
        return string.Equals(Path.GetFileNameWithoutExtension(p), expectedBaseName, StringComparison.OrdinalIgnoreCase);
    }

    private static List<string> EnumeratePidTempDirs(uint pid)
    {
        var matches = new List<KeyValuePair<DateTime, string>>();
        string bambooModelRoot = Path.Combine(Path.GetTempPath(), "bamboo_model");
        if (!Directory.Exists(bambooModelRoot)) return new List<string>();

        string pidStr = pid.ToString();
        string pidTag = "#" + pidStr + "#";
        var candidates = new List<string>();

        try
        {
            foreach (string sub in Directory.GetDirectories(bambooModelRoot))
            {
                candidates.Add(sub);
                try { candidates.AddRange(Directory.GetDirectories(sub)); } catch {}
            }
        }
        catch {}

        foreach (string dir in candidates)
        {
            try
            {
                string lockFile = Path.Combine(dir, "lock.txt");
                bool lockMatches = false;
                if (File.Exists(lockFile))
                {
                    string lockPid = File.ReadAllText(lockFile, Encoding.UTF8).Trim();
                    if (!string.Equals(lockPid, pidStr, StringComparison.Ordinal))
                        continue;
                    lockMatches = true;
                }

                string dirName = Path.GetFileName(dir) ?? "";
                if (!lockMatches && dirName.IndexOf(pidTag, StringComparison.Ordinal) < 0)
                    continue;

                string originFile = Path.Combine(dir, "origin.txt");
                DateTime ts = File.Exists(originFile)
                    ? File.GetLastWriteTimeUtc(originFile)
                    : Directory.GetLastWriteTimeUtc(dir);
                matches.Add(new KeyValuePair<DateTime, string>(ts, dir));
            }
            catch {}
        }

        matches.Sort((a, b) => b.Key.CompareTo(a.Key));
        return matches.Select(kv => kv.Value).ToList();
    }

    private static string FindPathFromBambooModelTemp(uint pid, string expectedBaseName)
    {
        foreach (string dir in EnumeratePidTempDirs(pid))
        {
            try
            {
                string originFile = Path.Combine(dir, "origin.txt");
                if (!File.Exists(originFile)) continue;
                string originPath = File.ReadAllText(originFile, Encoding.UTF8).Trim();
                if (MatchesExpected3mf(originPath, expectedBaseName))
                    return NormalizeCandidate3mfPath(originPath);
            }
            catch {}
        }
        return null;
    }

    private static bool HasWorkspaceObjectsInTemp(uint pid)
    {
        foreach (string dir in EnumeratePidTempDirs(pid))
        {
            try
            {
                string objsDir = Path.Combine(dir, @"3D\Objects");
                if (Directory.Exists(objsDir) && Directory.GetFiles(objsDir, "*.model").Length > 0)
                    return true;
                if (File.Exists(Path.Combine(dir, ".3mf")))
                    return true;
            }
            catch {}
        }
        return false;
    }

    private static string FindPathFromProcessCommandLine(uint pid, string expectedBaseName)
    {
        try
        {
            using (var searcher = new ManagementObjectSearcher(
                "SELECT CommandLine FROM Win32_Process WHERE ProcessId = " + pid))
            {
                foreach (ManagementObject obj in searcher.Get())
                {
                    string cmd = obj["CommandLine"] as string;
                    if (string.IsNullOrWhiteSpace(cmd)) continue;

                    // Parse quoted paths first, then whitespace-separated tokens
                    foreach (Match m in Regex.Matches(cmd, "\"([^\"]+\\.3mf)\"", RegexOptions.IgnoreCase))
                    {
                        if (MatchesExpected3mf(m.Groups[1].Value, expectedBaseName))
                            return NormalizeCandidate3mfPath(m.Groups[1].Value);
                    }
                    foreach (Match m in Regex.Matches(cmd, @"(?:^|\s)([^\s""]+\.3mf)(?=\s|$)", RegexOptions.IgnoreCase))
                    {
                        if (MatchesExpected3mf(m.Groups[1].Value, expectedBaseName))
                            return NormalizeCandidate3mfPath(m.Groups[1].Value);
                    }
                }
            }
        }
        catch {}
        return null;
    }

    private static string UnescapeJsonString(string raw)
    {
        try { return Regex.Unescape(raw); }
        catch { return raw.Replace("\\\\", "\\").Replace("\\/", "/"); }
    }

    private static string FindPathFromBambuConf(string expectedBaseName)
    {
        var folderHints = new List<string>();
        string[] confPaths = new[] { BambuConf, BambuConf + ".bak" };

        foreach (string confPath in confPaths)
        {
            if (!File.Exists(confPath)) continue;
            try
            {
                string raw = File.ReadAllText(confPath, Encoding.UTF8);
                int lastBrace = raw.LastIndexOf('}');
                if (lastBrace > 0)
                {
                    string jsonBody = raw.Substring(0, lastBrace + 1);
                    var ser = new JavaScriptSerializer { MaxJsonLength = int.MaxValue };
                    var root = ser.Deserialize<Dictionary<string, object>>(jsonBody);
                    if (root != null)
                    {
                        if (root.ContainsKey("recent_projects") && root["recent_projects"] is Dictionary<string, object>)
                        {
                            var rp = (Dictionary<string, object>)root["recent_projects"];
                            foreach (var val in rp.Values)
                            {
                                string cand = val != null ? val.ToString() : "";
                                if (MatchesExpected3mf(cand, expectedBaseName))
                                    return NormalizeCandidate3mfPath(cand);
                            }
                        }

                        CollectFolderHint(root, "app", new[] { "last_export_path", "download_path" }, folderHints);
                        CollectFolderHint(root, "recent", new[] { "last_opened_folder", "settings_folder" }, folderHints);
                    }
                }
            }
            catch
            {
                // Fallback regex if BambuStudio.conf is mid-write
                try
                {
                    string raw = File.ReadAllText(confPath, Encoding.UTF8);
                    foreach (Match m in Regex.Matches(raw, "\"\\d{3}\"\\s*:\\s*\"([^\"]+\\.3mf)\"", RegexOptions.IgnoreCase))
                    {
                        string cand = UnescapeJsonString(m.Groups[1].Value);
                        if (MatchesExpected3mf(cand, expectedBaseName))
                            return NormalizeCandidate3mfPath(cand);
                    }
                }
                catch {}
            }
        }

        foreach (string folder in folderHints.Distinct(StringComparer.OrdinalIgnoreCase))
        {
            string cand = Path.Combine(folder, expectedBaseName + ".3mf");
            if (File.Exists(cand)) return cand;
        }
        return null;
    }

    private static void CollectFolderHint(Dictionary<string, object> root, string sectionKey, string[] fieldKeys, List<string> dst)
    {
        if (!root.ContainsKey(sectionKey) || !(root[sectionKey] is Dictionary<string, object>)) return;
        var sec = (Dictionary<string, object>)root[sectionKey];
        foreach (string fk in fieldKeys)
        {
            if (sec.ContainsKey(fk) && sec[fk] != null)
            {
                string dir = sec[fk].ToString().Trim().Replace('/', '\\');
                if (!string.IsNullOrEmpty(dir) && Directory.Exists(dir))
                    dst.Add(dir);
            }
        }
    }

    private string ResolveActive3mfPath(uint pid, string windowTitle)
    {
        string clean = ExtractProjectTitle(windowTitle);
        if (IsUntitledTitle(clean))
            return null;

        // 1. Authoritative source: Bambu Studio's active per-PID temp workspace origin.txt
        string fromTemp = FindPathFromBambooModelTemp(pid, clean);
        if (!string.IsNullOrEmpty(fromTemp)) return fromTemp;

        // 2. Process command line (when opened via Explorer / CLI, even if absent from recent_projects)
        string fromCmd = FindPathFromProcessCommandLine(pid, clean);
        if (!string.IsNullOrEmpty(fromCmd)) return fromCmd;

        // 3. BambuStudio.conf recent_projects + remembered export/open folders
        string fromConf = FindPathFromBambuConf(clean);
        if (!string.IsNullOrEmpty(fromConf)) return fromConf;

        // 4. Common user folders fallback
        string[] commonDirs = new[]
        {
            WorkDir,
            Path.Combine(Environment.GetFolderPath(Environment.SpecialFolder.UserProfile), "Downloads"),
            Environment.GetFolderPath(Environment.SpecialFolder.DesktopDirectory),
            Environment.GetFolderPath(Environment.SpecialFolder.MyDocuments),
        };
        foreach (string dir in commonDirs)
        {
            if (string.IsNullOrEmpty(dir)) continue;
            string cand = Path.Combine(dir, clean + ".3mf");
            if (File.Exists(cand)) return cand;
        }

        return null;
    }

    private static void FocusWindow(IntPtr hwnd)
    {
        if (IsIconic(hwnd)) ShowWindow(hwnd, SW_RESTORE);
        SetForegroundWindow(hwnd);
        for (int i = 0; i < 15; i++)
        {
            if (GetForegroundWindow() == hwnd) break;
            Thread.Sleep(40);
            SetForegroundWindow(hwnd);
        }
        Thread.Sleep(90);
    }

    private static void SendCtrlKey(byte vk)
    {
        byte ctrlScan = (byte)MapVirtualKey(VK_CONTROL, 0);
        byte keyScan = (byte)MapVirtualKey(vk, 0);
        try
        {
            keybd_event(VK_CONTROL, ctrlScan, 0, UIntPtr.Zero);
            keybd_event(vk, keyScan, 0, UIntPtr.Zero);
            Thread.Sleep(45);
        }
        finally
        {
            keybd_event(vk, keyScan, KEYEVENTF_KEYUP, UIntPtr.Zero);
            keybd_event(VK_CONTROL, ctrlScan, KEYEVENTF_KEYUP, UIntPtr.Zero);
        }
    }

    private static void SendCtrlS()
    {
        SendCtrlKey(VK_S);
    }

    private static bool WaitForFileUnlocked(string filePath, int timeoutMs)
    {
        int tries = Math.Max(1, timeoutMs / 100);
        for (int i = 0; i < tries; i++)
        {
            try
            {
                if (File.Exists(filePath) && new FileInfo(filePath).Length > 0)
                {
                    using (var fs = File.Open(filePath, FileMode.Open, FileAccess.ReadWrite, FileShare.None))
                    {
                        return true;
                    }
                }
            }
            catch {}
            Thread.Sleep(100);
        }
        return false;
    }

    private static IntPtr FindCommonFileDialog(uint pid, IntPtr mainHwnd, out IntPtr editHwnd, out IntPtr okBtnHwnd)
    {
        IntPtr foundDlg = IntPtr.Zero;
        IntPtr foundEdit = IntPtr.Zero;
        IntPtr foundBtn = IntPtr.Zero;

        EnumWindows((h, l) => {
            if (h == mainHwnd || !IsWindowVisible(h)) return true;
            uint winPid;
            GetWindowThreadProcessId(h, out winPid);
            if (winPid != pid) return true;

            var cls = new StringBuilder(64);
            GetClassName(h, cls, 64);
            if (cls.ToString() != "#32770") return true;

            IntPtr candidateEdit = IntPtr.Zero;
            IntPtr fallbackEdit = IntPtr.Zero;
            IntPtr candidateBtn = IntPtr.Zero;

            EnumChildWindows(h, (c, l2) => {
                var ccls = new StringBuilder(64);
                GetClassName(c, ccls, 64);
                string cName = ccls.ToString();
                int ctrlId = GetDlgCtrlID(c);

                if (cName == "Edit" && IsWindowVisible(c))
                {
                    // 1001 = Save File Dialog filename Edit; 1148 = Open File Dialog filename Edit
                    if (ctrlId == 1001 || ctrlId == 1148)
                        candidateEdit = c;
                    else if (ctrlId != 41477)
                    {
                        var pCls = new StringBuilder(64);
                        IntPtr parent = GetParent(c);
                        if (parent != IntPtr.Zero) GetClassName(parent, pCls, 64);
                        if (pCls.ToString() == "ComboBox") fallbackEdit = c;
                    }
                }
                else if (cName == "Button" && ctrlId == 1 && IsWindowVisible(c))
                {
                    candidateBtn = c;
                }
                return true;
            }, IntPtr.Zero);

            IntPtr resolvedEdit = candidateEdit != IntPtr.Zero ? candidateEdit : fallbackEdit;
            if (resolvedEdit != IntPtr.Zero && candidateBtn != IntPtr.Zero)
            {
                foundDlg = h;
                foundEdit = resolvedEdit;
                foundBtn = candidateBtn;
                return false;
            }
            return true;
        }, IntPtr.Zero);

        editHwnd = foundEdit;
        okBtnHwnd = foundBtn;
        return foundDlg;
    }

    private static IntPtr FindSaveFileDialog(uint pid, IntPtr mainHwnd, out IntPtr editHwnd, out IntPtr saveBtnHwnd)
    {
        return FindCommonFileDialog(pid, mainHwnd, out editHwnd, out saveBtnHwnd);
    }

    private static void SetCommonDialogFilePathAndConfirm(IntPtr dlgHwnd, IntPtr editHwnd, IntPtr okBtnHwnd, string filePath)
    {
        Thread.Sleep(160);
        SetForegroundWindow(dlgHwnd);

        // EM_SETSEL + EM_REPLACESEL triggers IFileDialog internal path sync (unlike WM_SETTEXT/UIA)
        for (int attempt = 0; attempt < 2; attempt++)
        {
            SendMessage(editHwnd, EM_SETSEL, IntPtr.Zero, (IntPtr)(-1));
            SendMessage(editHwnd, EM_REPLACESEL, (IntPtr)1, filePath);
            Thread.Sleep(110);
            if (string.Equals(GetWindowTitleText(editHwnd).Trim(), filePath, StringComparison.OrdinalIgnoreCase))
                break;
            Thread.Sleep(90);
        }

        SendMessage(okBtnHwnd, BM_CLICK, IntPtr.Zero, IntPtr.Zero);
    }

    private static bool CompleteSaveFileDialog(IntPtr dlgHwnd, IntPtr editHwnd, IntPtr saveBtnHwnd, IntPtr mainHwnd, string targetPath)
    {
        try
        {
            Directory.CreateDirectory(Path.GetDirectoryName(targetPath));
            if (File.Exists(targetPath)) File.Delete(targetPath);
        }
        catch {}

        SetCommonDialogFilePathAndConfirm(dlgHwnd, editHwnd, saveBtnHwnd, targetPath);

        for (int i = 0; i < 150; i++)
        {
            Thread.Sleep(100);
            bool dlgGone = !IsWindow(dlgHwnd) || !IsWindowVisible(dlgHwnd);
            if (dlgGone && File.Exists(targetPath) && !IsWindowDirty(mainHwnd))
            {
                if (WaitForFileUnlocked(targetPath, 5000))
                {
                    Thread.Sleep(200);
                    return true;
                }
            }
        }

        return !IsWindow(dlgHwnd) && File.Exists(targetPath) && WaitForFileUnlocked(targetPath, 2000);
    }

    private bool AutoSaveIfDirty(IntPtr hwnd, uint pid, string filePath, out string savedPath)
    {
        savedPath = filePath;
        if (!IsWindowDirty(hwnd))
            return WaitForFileUnlocked(filePath, 2000);

        DateTime beforeWrite = File.Exists(filePath) ? File.GetLastWriteTimeUtc(filePath) : DateTime.MinValue;
        FocusWindow(hwnd);
        SendCtrlS();

        // Wait up to 12s for Bambu Studio to finish writing the .3mf (or handle unexpected Save As dialog)
        for (int i = 0; i < 120; i++)
        {
            Thread.Sleep(100);

            IntPtr editHwnd, saveBtnHwnd;
            IntPtr dlgHwnd = FindSaveFileDialog(pid, hwnd, out editHwnd, out saveBtnHwnd);
            if (dlgHwnd != IntPtr.Zero)
            {
                string fallbackTemp = Path.Combine(WorkDir, "Bridge_Project_" + DateTime.Now.ToString("yyyyMMdd_HHmmss_fff") + ".3mf");
                if (CompleteSaveFileDialog(dlgHwnd, editHwnd, saveBtnHwnd, hwnd, fallbackTemp))
                {
                    savedPath = fallbackTemp;
                    return true;
                }
                return false;
            }

            if (!IsWindowDirty(hwnd))
            {
                DateTime nowWrite = File.Exists(filePath) ? File.GetLastWriteTimeUtc(filePath) : DateTime.MinValue;
                if (nowWrite > beforeWrite || i >= 5)
                {
                    if (WaitForFileUnlocked(filePath, 4000))
                    {
                        Thread.Sleep(200);
                        return true;
                    }
                }
            }
        }
        return false;
    }

    private string SaveUntitledToTemp3mf(IntPtr hwnd, uint pid, out bool wasCleanEmpty)
    {
        wasCleanEmpty = false;
        bool wasDirty = IsWindowDirty(hwnd);
        bool hasTempObjects = HasWorkspaceObjectsInTemp(pid);

        FocusWindow(hwnd);
        SendCtrlS();

        for (int i = 0; i < 70; i++)
        {
            Thread.Sleep(50);
            IntPtr editHwnd, saveBtnHwnd;
            IntPtr dlgHwnd = FindSaveFileDialog(pid, hwnd, out editHwnd, out saveBtnHwnd);
            if (dlgHwnd != IntPtr.Zero)
            {
                string tempProj = Path.Combine(WorkDir, "Bridge_Project_" + DateTime.Now.ToString("yyyyMMdd_HHmmss_fff") + ".3mf");
                if (CompleteSaveFileDialog(dlgHwnd, editHwnd, saveBtnHwnd, hwnd, tempProj))
                    return tempProj;
                return null;
            }
        }

        if (!wasDirty && !IsWindowDirty(hwnd) && !hasTempObjects)
            wasCleanEmpty = true;

        return null;
    }

    private string RunPythonEngine(string args)
    {
        var psi = new ProcessStartInfo
        {
            FileName = "python",
            Arguments = string.Format("\"{0}\" {1}", EnginePy, args),
            UseShellExecute = false,
            RedirectStandardOutput = true,
            RedirectStandardError = true,
            CreateNoWindow = true,
            StandardOutputEncoding = Encoding.UTF8
        };
        using (var proc = Process.Start(psi))
        {
            string stdout = proc.StandardOutput.ReadToEnd();
            string stderr = proc.StandardError.ReadToEnd();
            proc.WaitForExit(90000);
            if (!string.IsNullOrWhiteSpace(stdout)) return stdout.Trim();
            throw new Exception(string.IsNullOrWhiteSpace(stderr) ? "Python engine failed" : stderr.Trim());
        }
    }

    private static void Log(string msg)
    {
        try
        {
            File.AppendAllText(LogFile, DateTime.Now.ToString("yyyy-MM-dd HH:mm:ss.fff") + " | " + msg + Environment.NewLine, Encoding.UTF8);
        }
        catch {}
    }

    private static Mutex instanceMutex = null;

    private static bool IsProcessElevated(uint pid)
    {
        IntPtr hProc = OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, false, pid);
        if (hProc == IntPtr.Zero) return false;
        IntPtr hTok = IntPtr.Zero;
        IntPtr buf = IntPtr.Zero;
        try
        {
            if (!OpenProcessToken(hProc, TOKEN_QUERY, out hTok))
                return false;
            buf = Marshal.AllocHGlobal(4);
            int retLen;
            if (GetTokenInformation(hTok, TokenElevation, buf, 4, out retLen))
                return Marshal.ReadInt32(buf) != 0;
            return false;
        }
        finally
        {
            if (buf != IntPtr.Zero) Marshal.FreeHGlobal(buf);
            if (hTok != IntPtr.Zero) CloseHandle(hTok);
            CloseHandle(hProc);
        }
    }

    private static bool IsCurrentProcessElevated()
    {
        return IsProcessElevated((uint)Process.GetCurrentProcess().Id);
    }

    private void RestartAsAdministrator()
    {
        try
        {
            string selfExe = Process.GetCurrentProcess().MainModule.FileName;
            Process.Start(new ProcessStartInfo(selfExe, "--elevated-restart")
            {
                Verb = "runas",
                UseShellExecute = true
            });
            trayIcon.Visible = false;
            if (instanceMutex != null)
            {
                try { instanceMutex.ReleaseMutex(); } catch {}
                try { instanceMutex.Dispose(); } catch {}
                instanceMutex = null;
            }
            Application.Current.Shutdown();
        }
        catch (Exception ex)
        {
            Log("RestartAsAdministrator cancelled/failed: " + ex.Message);
            ShowToast("Admin restart cancelled — close elevated Bambu Studio or run bridge as Admin", true);
        }
    }

    private bool CheckElevationForTarget(uint targetPid)
    {
        if (IsCurrentProcessElevated()) return true;
        if (!IsProcessElevated(targetPid)) return true;

        Log("UIPI mismatch detected: targetPid=" + targetPid + " is elevated while BambuPlateBridge is not");
        var answer = MessageBox.Show(
            "Bambu Studio is currently running as Administrator, so Windows blocks Bambu Studio Plate Bridge from controlling or refreshing it.\n\n" +
            "Restart Bambu Studio Plate Bridge as Administrator now?",
            "Bambu Studio Plate Bridge — Elevation Required",
            MessageBoxButton.YesNo,
            MessageBoxImage.Warning
        );
        if (answer == MessageBoxResult.Yes)
        {
            RestartAsAdministrator();
        }
        else
        {
            ShowToast("Bambu Studio runs as Admin — right-click tray icon > Restart as Administrator", true);
        }
        return false;
    }

    private static string ResolveBambuExeForPid(uint pid)
    {
        try
        {
            var proc = Process.GetProcessById((int)pid);
            string exePath = proc.MainModule != null ? proc.MainModule.FileName : null;
            if (!string.IsNullOrEmpty(exePath) && File.Exists(exePath))
                return exePath;
        }
        catch {}
        return BambuExe;
    }

    private static bool ReloadInPlaceViaCtrlO(IntPtr targetHwnd, uint targetPid, string fileToOpen)
    {
        if (!IsWindow(targetHwnd) || !File.Exists(fileToOpen))
            return false;

        FocusWindow(targetHwnd);
        SendCtrlKey(VK_O);

        IntPtr dlgHwnd = IntPtr.Zero;
        IntPtr editHwnd = IntPtr.Zero;
        IntPtr openBtnHwnd = IntPtr.Zero;

        for (int i = 0; i < 60; i++)
        {
            Thread.Sleep(50);
            dlgHwnd = FindCommonFileDialog(targetPid, targetHwnd, out editHwnd, out openBtnHwnd);
            if (dlgHwnd != IntPtr.Zero)
                break;
        }

        if (dlgHwnd == IntPtr.Zero)
        {
            Log("ReloadInPlaceViaCtrlO: Open dialog not found (fg=" + GetForegroundWindow() + " target=" + targetHwnd + ")");
            return false;
        }

        Log("ReloadInPlaceViaCtrlO: Found dialog hwnd=" + dlgHwnd + " edit=" + editHwnd + " btn=" + openBtnHwnd);
        SetCommonDialogFilePathAndConfirm(dlgHwnd, editHwnd, openBtnHwnd, fileToOpen);

        for (int i = 0; i < 60; i++)
        {
            Thread.Sleep(100);
            if (!IsWindow(dlgHwnd) || !IsWindowVisible(dlgHwnd))
            {
                Thread.Sleep(350);
                SetForegroundWindow(targetHwnd);
                return true;
            }
        }

        Log("ReloadInPlaceViaCtrlO: Dialog did not close within 6s");
        return false;
    }

    private static bool CloseAndReloadBambuWindow(IntPtr targetHwnd, uint targetPid, string fileToOpen)
    {
        string bambuExePath = ResolveBambuExeForPid(targetPid);
        if (IsWindow(targetHwnd))
        {
            bool posted = PostMessage(targetHwnd, WM_CLOSE, IntPtr.Zero, IntPtr.Zero);
            if (!posted)
                Log("CloseAndReloadBambuWindow: PostMessage(WM_CLOSE) failed err=" + Marshal.GetLastWin32Error());
        }

        bool exited = true;
        try
        {
            var proc = Process.GetProcessById((int)targetPid);
            exited = proc.WaitForExit(10000);
        }
        catch {}

        if (!exited)
            return false;

        Thread.Sleep(250);
        var launched = Process.Start(new ProcessStartInfo(bambuExePath, "\"" + fileToOpen + "\"") { UseShellExecute = true });
        if (launched != null)
        {
            for (int i = 0; i < 40; i++)
            {
                Thread.Sleep(150);
                try
                {
                    launched.Refresh();
                    if (launched.MainWindowHandle != IntPtr.Zero && IsWindowVisible(launched.MainWindowHandle))
                        break;
                }
                catch { break; }
            }
        }
        return true;
    }

    private static bool ReloadProjectInTargetWindow(IntPtr targetHwnd, uint targetPid, string fileToOpen)
    {
        // Primary: instant in-place reload via Ctrl+O (no Bambu Studio restart or splash screen)
        Log("ReloadInPlaceViaCtrlO start pid=" + targetPid + " file=" + fileToOpen);
        if (ReloadInPlaceViaCtrlO(targetHwnd, targetPid, fileToOpen))
        {
            Log("ReloadInPlaceViaCtrlO succeeded");
            return true;
        }

        // Fallback: close and reopen target window cleanly if Ctrl+O dialog did not appear
        Log("ReloadInPlaceViaCtrlO did not detect dialog; falling back to CloseAndReloadBambuWindow");
        bool ok = CloseAndReloadBambuWindow(targetHwnd, targetPid, fileToOpen);
        Log("CloseAndReloadBambuWindow result=" + ok);
        return ok;
    }

    private string TrySaveAndResolveNamedPath(IntPtr targetHwnd, uint targetPid, bool allowSaveDialogFallback)
    {
        FocusWindow(targetHwnd);
        SendCtrlS();

        for (int i = 0; i < 60; i++)
        {
            Thread.Sleep(100);
            IntPtr ed, btn;
            IntPtr dlg = FindSaveFileDialog(targetPid, targetHwnd, out ed, out btn);
            if (dlg != IntPtr.Zero)
            {
                if (!allowSaveDialogFallback) return null;
                string fallbackTemp = Path.Combine(WorkDir, "Bridge_Project_" + DateTime.Now.ToString("yyyyMMdd_HHmmss_fff") + ".3mf");
                return CompleteSaveFileDialog(dlg, ed, btn, targetHwnd, fallbackTemp) ? fallbackTemp : null;
            }

            string nowTitle = GetWindowTitleText(targetHwnd);
            string cand = ResolveActive3mfPath(targetPid, nowTitle);
            if (!string.IsNullOrEmpty(cand) && !IsWindowDirty(targetHwnd))
            {
                if (WaitForFileUnlocked(cand, 4000)) return cand;
            }
        }
        return ResolveActive3mfPath(targetPid, GetWindowTitleText(targetHwnd));
    }

    private async void OnCopyPlateClick(object sender, RoutedEventArgs e)
    {
        if (isBusy || currentBambuHwnd == IntPtr.Zero) return;

        IntPtr targetHwnd = currentBambuHwnd;
        uint targetPid = currentBambuPid;
        if (!CheckElevationForTarget(targetPid)) return;
        string title = GetWindowTitleText(targetHwnd);
        string cleanTitle = ExtractProjectTitle(title);

        string filePath = ResolveActive3mfPath(targetPid, title);
        if (string.IsNullOrEmpty(filePath) && !IsUntitledTitle(cleanTitle) && IsWindowDirty(targetHwnd))
        {
            isBusy = true;
            StartLoading("Saving project...", 0.25);
            try
            {
                filePath = await Task.Run(() => TrySaveAndResolveNamedPath(targetHwnd, targetPid, false));
            }
            finally
            {
                StopLoading();
                isBusy = false;
            }
        }

        if (string.IsNullOrEmpty(filePath))
        {
            ShowToast("Save this project as a .3mf first (Ctrl+S)", true);
            SetForegroundWindow(targetHwnd);
            return;
        }

        isBusy = true;
        long srcBytes = GetFileSizeBytes(filePath);
        StartLoading(IsWindowDirty(targetHwnd) ? "Saving project..." : "Reading plates...", 0.25, srcBytes);

        try
        {
            string activePath = filePath;
            bool saved = await Task.Run(() => AutoSaveIfDirty(targetHwnd, targetPid, filePath, out activePath));
            if (!saved || string.IsNullOrEmpty(activePath))
            {
                StopLoading();
                ShowToast("Could not auto-save project — press Ctrl+S first", true);
                return;
            }
            filePath = activePath;
            UpdateLoading("Inspecting plates...", 0.55, GetFileSizeBytes(filePath));

            // Clear old thumbnails
            foreach (var f in Directory.GetFiles(ThumbsDir, "*.png"))
            {
                try { File.Delete(f); } catch {}
            }

            string json = await Task.Run(() =>
                RunPythonEngine(string.Format("inspect \"{0}\" \"{1}\"", filePath, ThumbsDir))
            );

            var ser = new JavaScriptSerializer();
            var data = ser.Deserialize<Dictionary<string, object>>(json);
            var platesObj = data["plates"] as System.Collections.ArrayList;

            if (platesObj == null || platesObj.Count == 0)
            {
                StopLoading();
                ShowToast("No plates found in this .3mf file", true);
                return;
            }

            if (platesObj.Count == 1)
            {
                var p0 = platesObj[0] as Dictionary<string, object>;
                int pidNum = Convert.ToInt32(p0["plater_id"]);
                await ExtractPlateAsync(filePath, pidNum);
                SetForegroundWindow(targetHwnd);
                return;
            }

            // Multiple plates: hide loading bar and show visual thumbnail picker right inside Bambu Studio!
            StopLoading();
            ShowPlatePicker(filePath, platesObj, targetHwnd);
        }
        catch (Exception ex)
        {
            Log("OnCopyPlateClick error: " + ex);
            StopLoading();
            ShowToast("Copy failed: " + ex.Message, true);
        }
        finally
        {
            StopLoading();
            isBusy = false;
        }
    }

    private void ShowPlatePicker(string filePath, System.Collections.ArrayList plates, IntPtr returnHwnd)
    {
        platePickerPanel.Children.Clear();
        pickerHeader.Text = string.Format("Pick Plate to Copy from \"{0}\" ({1} plates)",
            Path.GetFileNameWithoutExtension(filePath), plates.Count);

        foreach (object item in plates)
        {
            var pl = item as Dictionary<string, object>;
            int pidNum = Convert.ToInt32(pl["plater_id"]);
            int objCount = Convert.ToInt32(pl["object_count"]);
            string thumbPath = pl.ContainsKey("thumbnail") && pl["thumbnail"] != null ? pl["thumbnail"].ToString() : "";
            string pname = pl.ContainsKey("name") && pl["name"] != null ? pl["name"].ToString() : "";

            var card = new Border
            {
                Width = 122,
                Background = new SolidColorBrush(Color.FromRgb(42, 44, 50)),
                BorderBrush = new SolidColorBrush(Color.FromRgb(70, 74, 84)),
                BorderThickness = new Thickness(1),
                CornerRadius = new CornerRadius(7),
                Margin = new Thickness(4),
                Padding = new Thickness(6),
                Cursor = objCount > 0 ? Cursors.Hand : Cursors.No,
                Opacity = objCount > 0 ? 1.0 : 0.45
            };

            var stack = new StackPanel { Orientation = Orientation.Vertical };

            if (!string.IsNullOrEmpty(thumbPath) && File.Exists(thumbPath))
            {
                var bmp = new BitmapImage();
                bmp.BeginInit();
                bmp.CacheOption = BitmapCacheOption.OnLoad;
                bmp.UriSource = new Uri(thumbPath);
                bmp.EndInit();
                bmp.Freeze();

                var img = new Image
                {
                    Source = bmp,
                    Width = 106,
                    Height = 80,
                    Stretch = Stretch.Uniform,
                    Margin = new Thickness(0, 0, 0, 4)
                };
                stack.Children.Add(img);
            }
            else
            {
                var placeholder = new Border
                {
                    Width = 106,
                    Height = 80,
                    Background = new SolidColorBrush(Color.FromRgb(30, 32, 36)),
                    CornerRadius = new CornerRadius(4),
                    Margin = new Thickness(0, 0, 0, 4),
                    Child = new TextBlock
                    {
                        Text = "Plate " + pidNum,
                        Foreground = Brushes.Gray,
                        HorizontalAlignment = HorizontalAlignment.Center,
                        VerticalAlignment = VerticalAlignment.Center
                    }
                };
                stack.Children.Add(placeholder);
            }

            stack.Children.Add(new TextBlock
            {
                Text = string.IsNullOrEmpty(pname) ? ("Plate " + pidNum) : ("P" + pidNum + ": " + pname),
                Foreground = Brushes.White,
                FontFamily = new FontFamily("Segoe UI"),
                FontSize = 11.5,
                FontWeight = FontWeights.SemiBold,
                TextTrimming = TextTrimming.CharacterEllipsis
            });

            stack.Children.Add(new TextBlock
            {
                Text = objCount == 1 ? "1 object" : (objCount + " objects"),
                Foreground = new SolidColorBrush(Color.FromRgb(165, 172, 182)),
                FontFamily = new FontFamily("Segoe UI"),
                FontSize = 10.5
            });

            card.Child = stack;

            if (objCount > 0)
            {
                card.MouseEnter += (s, e) => {
                    card.BorderBrush = new SolidColorBrush(Color.FromRgb(0, 174, 66));
                    card.Background = new SolidColorBrush(Color.FromRgb(48, 56, 52));
                };
                card.MouseLeave += (s, e) => {
                    card.BorderBrush = new SolidColorBrush(Color.FromRgb(70, 74, 84));
                    card.Background = new SolidColorBrush(Color.FromRgb(42, 44, 50));
                };
                int chosenPid = pidNum;
                card.MouseLeftButtonUp += async (s, e) => {
                    platePickerPopup.IsOpen = false;
                    pickerOpen = false;
                    if (isBusy) return;
                    isBusy = true;
                    StartLoading("Cloning Plate " + chosenPid + "...", 0.40, GetFileSizeBytes(filePath));
                    try
                    {
                        await ExtractPlateAsync(filePath, chosenPid);
                    }
                    catch (Exception ex)
                    {
                        Log("Picker ExtractPlateAsync error: " + ex);
                        StopLoading();
                        ShowToast("Copy failed: " + ex.Message, true);
                    }
                    finally
                    {
                        StopLoading();
                        isBusy = false;
                        SetForegroundWindow(returnHwnd);
                    }
                };
            }

            platePickerPanel.Children.Add(card);
        }

        pickerOpen = true;
        platePickerPopup.IsOpen = true;
    }

    private async Task ExtractPlateAsync(string srcFile, int platerId)
    {
        UpdateLoading("Cloning Plate " + platerId + "...", 0.78, GetFileSizeBytes(srcFile));
        string resJson = await Task.Run(() =>
            RunPythonEngine(string.Format("extract \"{0}\" {1} \"{2}\"", srcFile, platerId, Clip3mf))
        );
        var ser = new JavaScriptSerializer();
        var res = ser.Deserialize<Dictionary<string, object>>(resJson);
        StopLoading();
        if (res.ContainsKey("ok") && Convert.ToBoolean(res["ok"]))
        {
            hasClipboard = true;
            copiedPlateNum = platerId;
            copiedObjectCount = Convert.ToInt32(res["object_count"]);
            copiedSourceName = Path.GetFileNameWithoutExtension(srcFile);
            UpdatePasteButtonVisual();
            ShowToast(string.Format("Copied Plate {0} ({1} obj) — switch window & click Paste Plate",
                platerId, copiedObjectCount), false);
        }
        else
        {
            string err = res.ContainsKey("error") ? res["error"].ToString() : "Unknown error";
            ShowToast("Copy error: " + err, true);
        }
    }

    private async void OnPastePlateClick(object sender, RoutedEventArgs e)
    {
        if (platePickerPopup != null && platePickerPopup.IsOpen)
        {
            platePickerPopup.IsOpen = false;
            pickerOpen = false;
        }
        if (isBusy || currentBambuHwnd == IntPtr.Zero) return;
        if (!hasClipboard || !File.Exists(Clip3mf))
        {
            ShowToast("Clipboard is empty — click Copy Plate first", true);
            return;
        }

        IntPtr targetHwnd = currentBambuHwnd;
        uint targetPid = currentBambuPid;
        if (!CheckElevationForTarget(targetPid)) return;
        string title = GetWindowTitleText(targetHwnd);
        string cleanTitle = ExtractProjectTitle(title);
        bool isUntitled = IsUntitledTitle(cleanTitle);
        Log("OnPastePlateClick pid=" + targetPid + " title=" + title + " isUntitled=" + isUntitled);

        isBusy = true;
        string initialTargetPath = ResolveActive3mfPath(targetPid, title);
        long initialBytes = GetFileSizeBytes(initialTargetPath);
        StartLoading(
            isUntitled ? "Auto-saving Untitled project..." : "Saving target project...",
            0.18,
            initialBytes);

        try
        {
            string targetPath = initialTargetPath;
            Log("Resolved targetPath=" + (targetPath ?? "<null>"));

            if (string.IsNullOrEmpty(targetPath))
            {
                if (isUntitled)
                {
                    bool wasCleanEmpty = false;
                    string savedTemp = await Task.Run(() => SaveUntitledToTemp3mf(targetHwnd, targetPid, out wasCleanEmpty));

                    if (!string.IsNullOrEmpty(savedTemp))
                    {
                        targetPath = savedTemp;
                    }
                    else if (wasCleanEmpty)
                    {
                        UpdateLoading("Opening cloned plate...", 0.78, GetFileSizeBytes(Clip3mf));
                        string standalone = Path.Combine(WorkDir, "Pasted_Plate_" + DateTime.Now.ToString("HHmmss") + ".3mf");
                        File.Copy(Clip3mf, standalone, true);
                        bool replaced = await Task.Run(() => ReloadProjectInTargetWindow(targetHwnd, targetPid, standalone));
                        StopLoading();
                        if (replaced)
                            ShowToast("Pasted plate into target window!", false);
                        else
                            ShowToast("Could not reload target window — open file manually", true);
                        return;
                    }
                    else
                    {
                        StopLoading();
                        ShowToast("Could not auto-save Untitled — press Ctrl+S once, then Paste Plate", true);
                        return;
                    }
                }
                else
                {
                    // Named project whose .3mf was not found yet: try saving via Ctrl+S (or Save dialog if prompted)
                    string resolvedAfterSave = await Task.Run(() => TrySaveAndResolveNamedPath(targetHwnd, targetPid, true));

                    if (string.IsNullOrEmpty(resolvedAfterSave))
                    {
                        StopLoading();
                        ShowToast("Could not locate .3mf path — save via File > Save As first", true);
                        return;
                    }
                    targetPath = resolvedAfterSave;
                }
            }
            else
            {
                // 1. Auto-save target window if dirty so no user changes are lost
                string savedPath = targetPath;
                bool savedOk = await Task.Run(() => AutoSaveIfDirty(targetHwnd, targetPid, targetPath, out savedPath));
                if (!savedOk || string.IsNullOrEmpty(savedPath))
                {
                    StopLoading();
                    ShowToast("Could not auto-save target project — press Ctrl+S manually", true);
                    return;
                }
                targetPath = savedPath;
            }

            // 2. Surgically merge copied plate + all settings/filaments into target .3mf
            long targetBytes = GetFileSizeBytes(targetPath);
            double targetMb = targetBytes / (1024.0 * 1024.0);
            string mergeLabel = targetMb >= 25.0
                ? string.Format("Merging into {0:0} MB project...", targetMb)
                : "Merging plate & settings...";
            UpdateLoading(mergeLabel, 0.55, targetBytes);

            Log("Merging clip into targetPath=" + targetPath);
            string resJson = await Task.Run(() =>
                RunPythonEngine(string.Format("paste \"{0}\" \"{1}\" \"{2}\"", Clip3mf, targetPath, BackupDir))
            );
            Log("Merge response=" + resJson);
            var ser = new JavaScriptSerializer();
            var res = ser.Deserialize<Dictionary<string, object>>(resJson);
            if (!res.ContainsKey("ok") || !Convert.ToBoolean(res["ok"]))
            {
                string err = res.ContainsKey("error") ? res["error"].ToString() : "Merge failed";
                StopLoading();
                ShowToast("Paste failed: " + err, true);
                return;
            }

            int newPlateId = Convert.ToInt32(res["new_plater_id"]);
            int pastedObjs = Convert.ToInt32(res["pasted_objects"]);
            int filAdded = res.ContainsKey("filaments_added") ? Convert.ToInt32(res["filaments_added"]) : 0;
            int brimEars = res.ContainsKey("brim_ears_copied") ? Convert.ToInt32(res["brim_ears_copied"]) : 0;
            int layerH = res.ContainsKey("layer_heights_copied") ? Convert.ToInt32(res["layer_heights_copied"]) : 0;

            UpdateLoading(string.Format("Reloading Plate {0} in Bambu Studio...", newPlateId), 0.84, GetFileSizeBytes(targetPath));

            // 3. Refresh target Bambu Studio window in-place via Ctrl+O (fallback: close & reopen)
            bool reloaded = await Task.Run(() => ReloadProjectInTargetWindow(targetHwnd, targetPid, targetPath));
            StopLoading();
            if (reloaded)
            {
                var extras = new List<string>();
                extras.Add(pastedObjs == 1 ? "1 obj" : pastedObjs + " obj");
                if (filAdded > 0) extras.Add(filAdded == 1 ? "+1 filament" : "+" + filAdded + " filaments");
                if (brimEars > 0) extras.Add("brim ears");
                if (layerH > 0) extras.Add("var layer height");
                ShowToast(string.Format("Done! Plate {0} cloned ({1})", newPlateId, string.Join(", ", extras)), false);
            }
            else
            {
                ShowToast("Could not refresh window — reopen saved .3mf manually", true);
            }
        }
        catch (Exception ex)
        {
            Log("OnPastePlateClick error: " + ex);
            StopLoading();
            ShowToast("Paste error: " + ex.Message, true);
        }
        finally
        {
            StopLoading();
            isBusy = false;
        }
    }

    private void SetupTrayIcon()
    {
        trayIcon = new Forms.NotifyIcon();
        trayIcon.Text = "Bambu Studio Plate Bridge (Copy/Paste Plates)";
        try
        {
            if (File.Exists(BambuExe))
                trayIcon.Icon = Drawing.Icon.ExtractAssociatedIcon(BambuExe);
            else
                trayIcon.Icon = Drawing.SystemIcons.Application;
        }
        catch { trayIcon.Icon = Drawing.SystemIcons.Application; }
        trayIcon.Visible = true;

        var menu = new Forms.ContextMenuStrip();
        menu.Items.Add(IsCurrentProcessElevated() ? "Bambu Studio Plate Bridge Active (Admin)" : "Bambu Studio Plate Bridge Active", null, null).Enabled = false;
        menu.Items.Add(new Forms.ToolStripSeparator());
        if (!IsCurrentProcessElevated())
        {
            menu.Items.Add("Restart as Administrator", null, (s, e) => RestartAsAdministrator());
        }
        menu.Items.Add("Clear Plate Clipboard", null, (s, e) => {
            ClearClipboardAndCache(false);
        });
        menu.Items.Add("Open Backups Folder", null, (s, e) => {
            Process.Start("explorer.exe", BackupDir);
        });
        menu.Items.Add(new Forms.ToolStripSeparator());
        menu.Items.Add("About", null, (s, e) => {
            try
            {
                string docPath = File.Exists(AboutTxt) ? AboutTxt : (File.Exists(ReadmeMd) ? ReadmeMd : null);
                if (!string.IsNullOrEmpty(docPath))
                {
                    Process.Start(new ProcessStartInfo(docPath) { UseShellExecute = true });
                }
                else
                {
                    MessageBox.Show(
                        "Bambu Studio Plate Bridge v2.1\n\n" +
                        "Created by Ilya Tsuprun in collaboration with Google Antigravity.\n\n" +
                        "MakerWorld: " + AuthorMakerWorldUrl + "\n" +
                        "LinkedIn: " + AuthorLinkedInUrl,
                        "About Bambu Studio Plate Bridge",
                        MessageBoxButton.OK,
                        MessageBoxImage.Information
                    );
                }
            }
            catch {}
        });
        menu.Items.Add(new Forms.ToolStripSeparator());
        menu.Items.Add("Exit Bambu Studio Plate Bridge", null, (s, e) => {
            trayIcon.Visible = false;
            Application.Current.Shutdown();
        });
        trayIcon.ContextMenuStrip = menu;
    }

    [STAThread]
    public static void Main(string[] args)
    {
        bool waitRestart = args != null && args.Any(a => string.Equals(a, "--elevated-restart", StringComparison.OrdinalIgnoreCase));
        bool createdNew;
        instanceMutex = new Mutex(true, "Local\\BambuPlateBridgeSingleInstance", out createdNew);
        try
        {
            if (!createdNew)
            {
                if (!waitRestart) return;
                bool acquired = false;
                try { acquired = instanceMutex.WaitOne(5000, false); }
                catch (AbandonedMutexException) { acquired = true; }
                if (!acquired) return;
            }
            var app = new Application();
            app.ShutdownMode = ShutdownMode.OnExplicitShutdown;
            var win = new BambuPlateBridge();
            app.MainWindow = win;
            app.Run();
        }
        finally
        {
            if (instanceMutex != null)
            {
                try { instanceMutex.ReleaseMutex(); } catch {}
                try { instanceMutex.Dispose(); } catch {}
                instanceMutex = null;
            }
        }
    }
}
