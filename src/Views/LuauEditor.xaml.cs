using System.Text;
using System.Text.RegularExpressions;
using System.Windows;
using System.Windows.Controls;
using System.Windows.Documents;
using System.Windows.Input;
using System.Windows.Media;
using System.Windows.Threading;

namespace Haumea.Views;

// Original Luau code editor: RichTextBox with per-line paragraphs, live syntax
// highlighting, a synced line-number gutter, auto-indent and 4-space tabs.
public partial class LuauEditor : UserControl
{
    private const int MaxHighlightLines = 6000;

    private enum Kind { Text, Comment, String, Number, Keyword, Builtin, Literal, Call, Property }

    private readonly record struct Token(Kind Kind, string Text);

    private static readonly Regex TokenRx = new(
        @"(?<comment>--.*$)|(?<string>""(?:\\.|[^""\\])*""|'(?:\\.|[^'\\])*')|(?<number>0[xX][0-9a-fA-F]+|\d+\.?\d*(?:[eE][+-]?\d+)?)|(?<ident>[A-Za-z_][A-Za-z0-9_]*)",
        RegexOptions.Compiled);

    private static readonly HashSet<string> Keywords = new(StringComparer.Ordinal)
    {
        "and", "break", "do", "else", "elseif", "end", "false", "for", "function", "if", "in", "local",
        "nil", "not", "or", "repeat", "return", "then", "true", "until", "while", "continue", "export", "type"
    };

    private static readonly HashSet<string> Literals = new(StringComparer.Ordinal) { "true", "false", "nil" };

    private static readonly HashSet<string> Builtins = new(StringComparer.Ordinal)
    {
        "game", "workspace", "script", "Instance", "Vector2", "Vector3", "CFrame", "Color3", "BrickColor",
        "UDim", "UDim2", "Enum", "TweenInfo", "NumberRange", "NumberSequence", "ColorSequence", "Ray",
        "Region3", "Rect", "Font", "task", "wait", "delay", "spawn", "tick", "time", "os", "math", "string",
        "table", "utf8", "coroutine", "debug", "bit32", "buffer", "print", "warn", "error", "assert", "pcall",
        "xpcall", "type", "typeof", "tostring", "tonumber", "select", "next", "pairs", "ipairs", "rawget",
        "rawset", "rawequal", "rawlen", "setmetatable", "getmetatable", "require", "loadstring", "getgenv",
        "getrenv", "identifyexecutor", "setclipboard", "writefile", "readfile", "isfile", "isfolder",
        "makefolder", "listfiles", "delfile", "request", "syn", "newcclosure", "hookfunction", "getconnections",
        "fireclickdetector", "fireproximityprompt", "firetouchinterest", "sethiddenproperty",
        "queue_on_teleport", "HttpGet", "HttpGetAsync", "HttpPost", "HttpPostAsync", "http_request",
        "gethui", "cloneref", "self", "_G", "shared"
    };

    private Brush _textBrush = Freeze("#E6EBF3");
    private Brush _commentBrush = Freeze("#6B7688");
    private Brush _stringBrush = Freeze("#9AD8B0");
    private Brush _numberBrush = Freeze("#E8B77A");
    private Brush _keywordBrush = Freeze("#9FB4FF");
    private Brush _builtinBrush = Freeze("#7CC4FF");
    private Brush _literalBrush = Freeze("#E89AB6");
    private Brush _callBrush = Freeze("#8AB6F0");
    private Brush _propertyBrush = Freeze("#AAB6CA");

    private readonly DispatcherTimer _highlightTimer;
    private readonly DispatcherTimer _themeTimer;
    private ScrollViewer? _scrollViewer;
    private bool _suppress;
    private bool _hooked;
    private double _fontSize = 12;
    private double _lineHeight = 18;

    public event EventHandler? ContentChanged;
    public event Action<int, int, int>? CaretInfoChanged;

    public LuauEditor()
    {
        InitializeComponent();
        _highlightTimer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(160) };
        _highlightTimer.Tick += (_, _) =>
        {
            _highlightTimer.Stop();
            ApplyHighlight();
        };
        _themeTimer = new DispatcherTimer { Interval = TimeSpan.FromMilliseconds(70) };
        _themeTimer.Tick += (_, _) =>
        {
            _themeTimer.Stop();
            ApplyThemeFormatting(rebuildHighlight: true);
        };
        Box.TextChanged += (_, _) =>
        {
            if (_suppress) return;
            _highlightTimer.Stop();
            _highlightTimer.Start();
            RaiseCaretInfo();
            ContentChanged?.Invoke(this, EventArgs.Empty);
        };
        Box.SelectionChanged += (_, _) => { if (!_suppress) RaiseCaretInfo(); };
        Box.PreviewKeyDown += Box_PreviewKeyDown;
        Loaded += (_, _) =>
        {
            HookScrollViewer();
            EnsureDocument();
            ApplyThemeFormatting(rebuildHighlight: false);
        };
        Services.ThemeService.ThemeChanged += OnThemeChanged;
        Unloaded += (_, _) => Services.ThemeService.ThemeChanged -= OnThemeChanged;
    }

    private void OnThemeChanged()
    {
        if (!IsLoaded) return;
        _themeTimer.Stop();
        _themeTimer.Start();
    }

    private Brush Res(string key, string fallbackHex)
    {
        if (Application.Current?.TryFindResource(key) is Brush b) return b;
        return Freeze(fallbackHex);
    }

    private void ApplyThemeFormatting(bool rebuildHighlight)
    {
        _textBrush = Res("CodeText", "#E6EBF3");
        _commentBrush = Res("CodeComment", "#6B7688");
        _stringBrush = Res("CodeString", "#9AD8B0");
        _numberBrush = Res("CodeNumber", "#E8B77A");
        _keywordBrush = Res("CodeKeyword", "#9FB4FF");
        _builtinBrush = Res("CodeBuiltin", "#7CC4FF");
        _literalBrush = Res("CodeLiteral", "#E89AB6");
        _callBrush = Res("CodeCall", "#8AB6F0");
        _propertyBrush = Res("CodeProperty", "#AAB6CA");

        _fontSize = Services.ThemeService.EditorFontSize;
        var codeFont = (FontFamily)FindResource("MonoFontFamily");
        Box.FontFamily = codeFont;
        if (Box.Document != null) Box.Document.FontFamily = codeFont;
        Gutter.FontFamily = codeFont;
        _lineHeight = Math.Round(_fontSize * 1.5, 1);
        Box.FontSize = _fontSize;
        Box.Document.FontSize = _fontSize;
        Gutter.FontSize = _fontSize;
        Gutter.LineHeight = _lineHeight;
        foreach (var block in Box.Document.Blocks)
        {
            if (block is Paragraph p)
            {
                p.LineHeight = _lineHeight;
                p.FontSize = _fontSize;
            }
        }
        Box.HorizontalScrollBarVisibility = Services.ThemeService.WrapLongLines
            ? ScrollBarVisibility.Disabled
            : ScrollBarVisibility.Auto;
        if (rebuildHighlight)
            ApplyHighlight();
        else
        {
            var lines = GetPlainText().Split('\n');
            SetPageWidth(lines);
            RaiseCaretInfo();
        }
    }

    public string EditorText
    {
        get => GetPlainText();
        set => SetPlainText(value);
    }

    public int CaretOffset
    {
        get => GetCaretOffset();
        set
        {
            _highlightTimer.Stop();
            RestoreCaret(Math.Max(0, value));
            RaiseCaretInfo();
            ScrollCaretIntoView();
        }
    }

    private static Brush Freeze(string hex)
    {
        var b = new SolidColorBrush((Color)ColorConverter.ConvertFromString(hex));
        b.Freeze();
        return b;
    }

    private void EnsureDocument()
    {
        if (Box.Document == null) Box.Document = new FlowDocument();
        Box.Document.SetResourceReference(FlowDocument.FontFamilyProperty, "MonoFontFamily");
        Box.Document.FontSize = _fontSize;
        if (Box.Document.Blocks.Count == 0)
        {
            Box.Document.Blocks.Add(NewParagraph(new[] { new Token(Kind.Text, "") }));
            UpdateGutter(1);
        }
    }

    private void HookScrollViewer()
    {
        if (_hooked) return;
        _scrollViewer = FindChild<ScrollViewer>(Box);
        if (_scrollViewer == null) return;
        _scrollViewer.ScrollChanged += (_, e) => GutterShift.Y = -e.VerticalOffset;
        _hooked = true;
    }

    private static T? FindChild<T>(DependencyObject parent) where T : DependencyObject
    {
        int n = VisualTreeHelper.GetChildrenCount(parent);
        for (int i = 0; i < n; i++)
        {
            var child = VisualTreeHelper.GetChild(parent, i);
            if (child is T t) return t;
            var found = FindChild<T>(child);
            if (found != null) return found;
        }
        return null;
    }

    public void FocusEditor()
    {
        Box.Focus();
        Keyboard.Focus(Box);
    }

    private void ScrollCaretIntoView()
    {
        var sv = _scrollViewer;
        if (sv == null) return;
        Dispatcher.BeginInvoke(DispatcherPriority.Loaded, new Action(() =>
        {
            try
            {
                if (!IsLoaded) return;
                var rect = Box.CaretPosition.GetCharacterRect(LogicalDirection.Forward);
                if (rect.IsEmpty) return;
                if (rect.Top < 0 || rect.Bottom > sv.ViewportHeight)
                    sv.ScrollToVerticalOffset(Math.Max(0, sv.VerticalOffset + rect.Top - Math.Max(0, (sv.ViewportHeight - rect.Height) / 2)));
                if (rect.Left < 0 || rect.Right > sv.ViewportWidth)
                    sv.ScrollToHorizontalOffset(Math.Max(0, sv.HorizontalOffset + rect.Left - 12));
            }
            catch
            {
                // Caret scrolling is cosmetic; never interrupt tab switching.
            }
        }));
    }

    public void SetPlainText(string text)
    {
        _highlightTimer.Stop();
        text = Normalize(text ?? "");
        _suppress = true;
        try
        {
            Box.Document.Blocks.Clear();
            var lines = text.Split('\n');
            foreach (var line in lines) Box.Document.Blocks.Add(BuildParagraph(line, lines.Length <= MaxHighlightLines));
            UpdateGutter(lines.Length);
            SetPageWidth(lines);
            var first = Box.Document.Blocks.FirstBlock as Paragraph;
            Box.CaretPosition = first?.ContentStart.GetInsertionPosition(LogicalDirection.Forward) ?? Box.Document.ContentStart;
        }
        finally
        {
            _suppress = false;
        }
        if (_scrollViewer != null)
        {
            _scrollViewer.ScrollToVerticalOffset(0);
            _scrollViewer.ScrollToHorizontalOffset(0);
        }
        GutterShift.Y = 0;
        RaiseCaretInfo();
    }

    private string GetPlainText()
    {
        var sb = new StringBuilder();
        bool first = true;
        foreach (var block in Box.Document.Blocks)
        {
            if (block is not Paragraph p) continue;
            if (!first) sb.Append('\n');
            first = false;
            sb.Append(new TextRange(p.ContentStart, p.ContentEnd).Text);
        }
        return Normalize(sb.ToString());
    }

    private static string Normalize(string s) => s.Replace("\r\n", "\n").Replace('\r', '\n');

    private int GetCaretOffset()
    {
        var range = new TextRange(Box.Document.ContentStart, Box.CaretPosition);
        return Normalize(range.Text).Length;
    }

    private void ApplyHighlight()
    {
        if (_suppress) return;
        int caret = GetCaretOffset();
        double vOff = _scrollViewer?.VerticalOffset ?? 0;
        double hOff = _scrollViewer?.HorizontalOffset ?? 0;
        string text = GetPlainText();
        _suppress = true;
        try
        {
            Box.Document.Blocks.Clear();
            var lines = text.Split('\n');
            bool style = lines.Length <= MaxHighlightLines;
            foreach (var line in lines) Box.Document.Blocks.Add(BuildParagraph(line, style));
            UpdateGutter(lines.Length);
            SetPageWidth(lines);
            RestoreCaret(caret);
        }
        finally
        {
            _suppress = false;
        }
        if (_scrollViewer != null)
        {
            var sv = _scrollViewer;
            Dispatcher.BeginInvoke(DispatcherPriority.Loaded, new Action(() =>
            {
                sv.ScrollToVerticalOffset(vOff);
                sv.ScrollToHorizontalOffset(hOff);
            }));
        }
        RaiseCaretInfo();
    }

    private void SetPageWidth(string[] lines)
    {
        double viewport = Math.Max(240, Box.ActualWidth - 40);
        if (Services.ThemeService.WrapLongLines)
        {
            Box.Document.PageWidth = viewport;
            return;
        }
        int maxLen = 0;
        foreach (var l in lines) if (l.Length > maxLen) maxLen = l.Length;
        double charWidth = _fontSize * 0.61;
        Box.Document.PageWidth = Math.Max(viewport, maxLen * charWidth + 46);
    }

    private Paragraph NewParagraph(IEnumerable<Token> tokens, bool style = true)
    {
        var p = new Paragraph
        {
            Margin = new Thickness(0),
            LineHeight = _lineHeight,
            LineStackingStrategy = LineStackingStrategy.BlockLineHeight
        };
        bool any = false;
        if (style)
        {
            foreach (var t in tokens)
            {
                if (t.Text.Length == 0) continue;
                any = true;
                p.Inlines.Add(MakeRun(t));
            }
        }
        if (!any) p.Inlines.Add(new Run("") { Foreground = _textBrush });
        return p;
    }

    private Run MakeRun(Token t)
    {
        var run = new Run(t.Text);
        switch (t.Kind)
        {
            case Kind.Comment:
                run.Foreground = _commentBrush;
                run.FontStyle = FontStyles.Italic;
                break;
            case Kind.String: run.Foreground = _stringBrush; break;
            case Kind.Number: run.Foreground = _numberBrush; break;
            case Kind.Keyword:
                run.Foreground = _keywordBrush;
                run.FontWeight = FontWeights.SemiBold;
                break;
            case Kind.Builtin: run.Foreground = _builtinBrush; break;
            case Kind.Literal: run.Foreground = _literalBrush; break;
            case Kind.Call: run.Foreground = _callBrush; break;
            case Kind.Property: run.Foreground = _propertyBrush; break;
            default: run.Foreground = _textBrush; break;
        }
        return run;
    }

    private Paragraph BuildParagraph(string line, bool style)
    {
        var p = new Paragraph
        {
            Margin = new Thickness(0),
            LineHeight = _lineHeight,
            LineStackingStrategy = LineStackingStrategy.BlockLineHeight
        };
        if (!style || line.Length == 0)
        {
            p.Inlines.Add(new Run("") { Foreground = _textBrush });
            return p;
        }

        int last = 0;
        string? prevWord = null;
        foreach (Match m in TokenRx.Matches(line))
        {
            if (m.Index > last)
            {
                string gap = line[last..m.Index];
                p.Inlines.Add(new Run(gap) { Foreground = _textBrush });
                if (!string.IsNullOrWhiteSpace(gap))
                {
                    char c = gap.TrimEnd()[^1];
                    prevWord = (c == '.' || c == ':') ? "." : null;
                }
            }
            last = m.Index + m.Length;

            if (m.Groups["comment"].Success)
            {
                p.Inlines.Add(MakeRun(new Token(Kind.Comment, m.Value)));
                break;
            }
            if (m.Groups["string"].Success)
            {
                p.Inlines.Add(MakeRun(new Token(Kind.String, m.Value)));
                prevWord = null;
                continue;
            }
            if (m.Groups["number"].Success)
            {
                p.Inlines.Add(MakeRun(new Token(Kind.Number, m.Value)));
                prevWord = null;
                continue;
            }

            string word = m.Value;
            Kind kind = Kind.Text;
            if (Keywords.Contains(word))
            {
                kind = Kind.Keyword;
            }
            else if (Literals.Contains(word))
            {
                kind = Kind.Literal;
            }
            else if (prevWord == "function")
            {
                kind = Kind.Call;
            }
            else if (prevWord == ".")
            {
                kind = Kind.Property;
            }
            else if (Builtins.Contains(word))
            {
                kind = Kind.Builtin;
            }
            else
            {
                int j = last;
                while (j < line.Length && char.IsWhiteSpace(line[j])) j++;
                if (j < line.Length && line[j] == '(') kind = Kind.Call;
            }
            p.Inlines.Add(MakeRun(new Token(kind, word)));
            prevWord = word;
        }

        if (last < line.Length)
        {
            p.Inlines.Add(new Run(line[last..]) { Foreground = _textBrush });
        }
        if (p.Inlines.Count == 0)
        {
            p.Inlines.Add(new Run("") { Foreground = _textBrush });
        }
        return p;
    }

    private void UpdateGutter(int lineCount)
    {
        if (lineCount <= 1)
        {
            Gutter.Text = "1";
            return;
        }
        var sb = new StringBuilder(lineCount * 4);
        for (int i = 1; i <= lineCount; i++)
        {
            if (i > 1) sb.Append('\n');
            sb.Append(i);
        }
        Gutter.Text = sb.ToString();
    }

    private void RestoreCaret(int offset)
    {
        Paragraph? target = null;
        int acc = 0;
        int posIn = 0;
        foreach (var block in Box.Document.Blocks)
        {
            if (block is not Paragraph p) continue;
            int len = Normalize(new TextRange(p.ContentStart, p.ContentEnd).Text).Length;
            if (offset <= acc + len)
            {
                target = p;
                posIn = offset - acc;
                break;
            }
            acc += len + 1;
        }
        if (target == null)
        {
            var lastP = Box.Document.Blocks.LastBlock as Paragraph;
            Box.CaretPosition = lastP?.ContentEnd.GetInsertionPosition(LogicalDirection.Backward) ?? Box.Document.ContentEnd;
            return;
        }
        Box.CaretPosition = FindPointer(target, posIn)
                            ?? target.ContentEnd.GetInsertionPosition(LogicalDirection.Backward);
    }

    private static TextPointer? FindPointer(Paragraph p, int offsetInLine)
    {
        if (offsetInLine <= 0)
            return p.ContentStart.GetInsertionPosition(LogicalDirection.Forward);
        int acc = 0;
        foreach (var inline in p.Inlines)
        {
            if (inline is Run r)
            {
                int len = r.Text.Length;
                if (offsetInLine <= acc + len)
                {
                    int k = offsetInLine - acc;
                    var tp = r.ContentStart.GetInsertionPosition(LogicalDirection.Forward);
                    for (int i = 0; i < k; i++)
                        tp = tp.GetNextInsertionPosition(LogicalDirection.Forward) ?? tp;
                    return tp;
                }
                acc += len;
            }
        }
        return p.ContentEnd.GetInsertionPosition(LogicalDirection.Backward);
    }

    private void RaiseCaretInfo()
    {
        try
        {
            string text = GetPlainText();
            int off = Math.Min(GetCaretOffset(), text.Length);
            int line = 1, col = 1;
            for (int i = 0; i < off; i++)
            {
                if (text[i] == '\n') { line++; col = 1; }
                else col++;
            }
            int lines = 1;
            foreach (char c in text) if (c == '\n') lines++;
            CaretInfoChanged?.Invoke(line, col, lines);
        }
        catch
        {
            // Caret info is cosmetic; never let it interrupt editing.
        }
    }

    private void Box_PreviewKeyDown(object sender, KeyEventArgs e)
    {
        if (e.Key == Key.Tab && Keyboard.Modifiers == ModifierKeys.None)
        {
            ReplaceSelection("    ");
            e.Handled = true;
        }
        else if (e.Key == Key.Enter && Keyboard.Modifiers == ModifierKeys.None)
        {
            string text = GetPlainText();
            int off = Math.Min(GetCaretOffset(), text.Length);
            int lineStart = off > 0 ? text.LastIndexOf('\n', off - 1) + 1 : 0;
            var indent = new StringBuilder();
            int i = lineStart;
            while (i < off && (text[i] == ' ' || text[i] == '\t'))
            {
                indent.Append(text[i] == '\t' ? "    " : " ");
                i++;
            }
            string extra = indent.ToString();
            if (extra.Length > 0)
            {
                Dispatcher.BeginInvoke(DispatcherPriority.Input, new Action(() =>
                {
                    if (!string.IsNullOrEmpty(extra) && Box.IsKeyboardFocused)
                        ReplaceSelection(extra);
                }));
            }
        }
    }

    public void ReplaceSelection(string text)
    {
        try
        {
            Box.BeginChange();
            var sel = Box.Selection;
            var start = sel.Start;
            var end = sel.End;
            if (start.CompareTo(end) == 0)
            {
                var tp = start;
                if (tp != null)
                {
                    tp.InsertTextInRun(text);
                    var next = tp.GetPositionAtOffset(text.Length, LogicalDirection.Forward) ?? Box.CaretPosition;
                    Box.CaretPosition = next;
                    Box.Selection.Select(next, next);
                }
            }
            else
            {
                var range = new TextRange(start, end);
                range.Text = text;
                var after = range.End;
                Box.CaretPosition = after;
                Box.Selection.Select(after, after);
            }
            Box.EndChange();
        }
        catch
        {
            // Position not inside a Run (e.g. empty paragraph): fall back to a line edit.
            try
            {
                string plain = GetPlainText();
                int off = Math.Min(GetCaretOffset(), plain.Length);
                plain = plain.Insert(off, text);
                SetPlainText(plain);
                RestoreCaret(off + text.Length);
            }
            catch
            {
                // Ignore duplicate fallback failure.
            }
        }
    }
}
