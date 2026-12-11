using System.Globalization;
using System.Runtime.InteropServices;
using System.Speech.Recognition;

namespace SchoolScheduleAI.Services.Assistant;

public sealed class WindowsDictationService : IDisposable
{
    private SpeechRecognitionEngine? _engine;
    private readonly List<string> _segments = [];

    public event EventHandler<string>? TextRecognized;
    public event EventHandler<string>? StatusChanged;

    public bool IsListening { get; private set; }

    public void Start()
    {
        if (IsListening)
            return;

        DisposeEngine();
        _segments.Clear();
        var greek = SpeechRecognitionEngine.InstalledRecognizers()
            .FirstOrDefault(info => info.Culture.TwoLetterISOLanguageName.Equals("el", StringComparison.OrdinalIgnoreCase));
        if (greek is null)
        {
            if (OperatingSystem.IsWindows())
            {
                WindowsVoiceTyping.Show();
                StatusChanged?.Invoke(this, "Δεν βρέθηκε Greek SAPI recognizer. Άνοιξα το Windows Voice Typing με Win+H στο ενεργό πεδίο κειμένου.");
                return;
            }
            throw new InvalidOperationException("Δεν βρέθηκε εγκατεστημένο Greek Windows Speech Recognition engine.");
        }

        _engine = CreateEngine(greek);
        _engine.SpeechRecognized += (_, args) =>
        {
            if (args.Result.Confidence < 0.45)
                return;
            var text = args.Result.Text.Trim();
            if (text.Length == 0)
                return;
            _segments.Add(text);
            TextRecognized?.Invoke(this, string.Join(" ", _segments));
        };
        _engine.RecognizeCompleted += (_, _) =>
        {
            IsListening = false;
            StatusChanged?.Invoke(this, "Η υπαγόρευση σταμάτησε.");
        };
        _engine.SetInputToDefaultAudioDevice();
        _engine.RecognizeAsync(RecognizeMode.Multiple);
        IsListening = true;
        StatusChanged?.Invoke(this, "Ακούω στα Ελληνικά...");
    }

    public void Stop()
    {
        if (!IsListening)
            return;
        try { _engine?.RecognizeAsyncCancel(); }
        catch { _engine?.RecognizeAsyncStop(); }
        IsListening = false;
    }

    private static SpeechRecognitionEngine CreateEngine(RecognizerInfo recognizer)
    {
        if (!recognizer.Culture.TwoLetterISOLanguageName.Equals("el", StringComparison.OrdinalIgnoreCase))
            throw new InvalidOperationException("Η υπαγόρευση απαιτεί ελληνική αναγνώριση ομιλίας.");
        var engine = new SpeechRecognitionEngine(recognizer);
        engine.LoadGrammar(new DictationGrammar { Name = "Greek dictation" });
        return engine;
    }

    private void DisposeEngine()
    {
        try { _engine?.RecognizeAsyncCancel(); } catch { }
        _engine?.Dispose();
        _engine = null;
    }

    public void Dispose()
    {
        Stop();
        DisposeEngine();
    }
}

internal static class WindowsVoiceTyping
{
    private const ushort KeyEventKeyUp = 0x0002;
    private const ushort VirtualKeyLeftWindows = 0x5B;
    private const ushort VirtualKeyH = 0x48;
    private const uint InputKeyboard = 1;

    public static void Show()
    {
        if (!OperatingSystem.IsWindows())
            return;
        var inputs = new[]
        {
            KeyboardInput(VirtualKeyLeftWindows, 0),
            KeyboardInput(VirtualKeyH, 0),
            KeyboardInput(VirtualKeyH, KeyEventKeyUp),
            KeyboardInput(VirtualKeyLeftWindows, KeyEventKeyUp),
        };
        var sent = SendInput((uint)inputs.Length, inputs, Marshal.SizeOf<Input>());
        if (sent != inputs.Length)
        {
            var error = Marshal.GetLastWin32Error();
            throw new InvalidOperationException($"Δεν μπόρεσα να ανοίξω το Windows Voice Typing με Win+H. SendInput έστειλε {sent}/{inputs.Length} πλήκτρα. Win32 error: {error}.");
        }
    }

    private static Input KeyboardInput(ushort virtualKey, uint flags) => new()
    {
        Type = InputKeyboard,
        Data = new InputUnion
        {
            Keyboard = new KeyboardInputData
            {
                VirtualKey = virtualKey,
                ScanCode = 0,
                Flags = flags,
                Time = 0,
                ExtraInfo = UIntPtr.Zero,
            }
        }
    };

    [DllImport("user32.dll", SetLastError = true)]
    private static extern uint SendInput(uint inputCount, Input[] inputs, int size);

    [StructLayout(LayoutKind.Sequential)]
    private struct Input
    {
        public uint Type;
        public InputUnion Data;
    }

    [StructLayout(LayoutKind.Explicit)]
    private struct InputUnion
    {
        [FieldOffset(0)] public MouseInputData Mouse;
        [FieldOffset(0)] public KeyboardInputData Keyboard;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct MouseInputData
    {
        public int X;
        public int Y;
        public uint MouseData;
        public uint Flags;
        public uint Time;
        public UIntPtr ExtraInfo;
    }

    [StructLayout(LayoutKind.Sequential)]
    private struct KeyboardInputData
    {
        public ushort VirtualKey;
        public ushort ScanCode;
        public uint Flags;
        public uint Time;
        public UIntPtr ExtraInfo;
    }
}
