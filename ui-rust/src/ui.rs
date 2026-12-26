use std::ops::Range;

use gpui::{
    actions, div, fill, font, point, prelude::*, px, relative, size, App, Bounds, ClipboardItem,
    Context, CursorStyle, Element, ElementId, ElementInputHandler, Entity, EntityInputHandler,
    FocusHandle, Focusable, GlobalElementId, Hsla, InspectorElementId, KeyBinding, LayoutId,
    MouseButton, MouseDownEvent, MouseMoveEvent, MouseUpEvent, PaintQuad, Pixels, Point, Render,
    ShapedLine, SharedString, Style, StyledText, TextAlign, TextRun, UTF16Selection, UnderlineStyle,
    Window, hsla,
};

use crate::editor::{SynKind, tokenize};
use crate::theme;

actions!(
    haumea_text,
    [
        Backspace,
        Delete,
        Left,
        Right,
        SelectLeft,
        SelectRight,
        SelectAll,
        Home,
        End,
        Paste,
        Cut,
        Copy,
        Newline,
        Tab,
        Up,
        Down,
        SelectUp,
        SelectDown,
    ]
);

pub fn bind_text_keys(cx: &mut App) {
    cx.bind_keys([
        KeyBinding::new("backspace", Backspace, Some("TextInput")),
        KeyBinding::new("delete", Delete, Some("TextInput")),
        KeyBinding::new("left", Left, Some("TextInput")),
        KeyBinding::new("right", Right, Some("TextInput")),
        KeyBinding::new("shift-left", SelectLeft, Some("TextInput")),
        KeyBinding::new("shift-right", SelectRight, Some("TextInput")),
        KeyBinding::new("cmd-a", SelectAll, Some("TextInput")),
        KeyBinding::new("cmd-v", Paste, Some("TextInput")),
        KeyBinding::new("cmd-c", Copy, Some("TextInput")),
        KeyBinding::new("cmd-x", Cut, Some("TextInput")),
        KeyBinding::new("home", Home, Some("TextInput")),
        KeyBinding::new("end", End, Some("TextInput")),
        KeyBinding::new("backspace", Backspace, Some("CodeEditor")),
        KeyBinding::new("delete", Delete, Some("CodeEditor")),
        KeyBinding::new("left", Left, Some("CodeEditor")),
        KeyBinding::new("right", Right, Some("CodeEditor")),
        KeyBinding::new("shift-left", SelectLeft, Some("CodeEditor")),
        KeyBinding::new("shift-right", SelectRight, Some("CodeEditor")),
        KeyBinding::new("cmd-a", SelectAll, Some("CodeEditor")),
        KeyBinding::new("cmd-v", Paste, Some("CodeEditor")),
        KeyBinding::new("cmd-c", Copy, Some("CodeEditor")),
        KeyBinding::new("cmd-x", Cut, Some("CodeEditor")),
        KeyBinding::new("home", Home, Some("CodeEditor")),
        KeyBinding::new("end", End, Some("CodeEditor")),
        KeyBinding::new("enter", Newline, Some("CodeEditor")),
        KeyBinding::new("tab", Tab, Some("CodeEditor")),
        KeyBinding::new("up", Up, Some("CodeEditor")),
        KeyBinding::new("down", Down, Some("CodeEditor")),
        KeyBinding::new("shift-up", SelectUp, Some("CodeEditor")),
        KeyBinding::new("shift-down", SelectDown, Some("CodeEditor")),
    ]);
}

fn offset_from_utf16(content: &str, offset: usize) -> usize {
    let mut utf8_offset = 0;
    let mut utf16_count = 0;
    for ch in content.chars() {
        if utf16_count >= offset {
            break;
        }
        utf16_count += ch.len_utf16();
        utf8_offset += ch.len_utf8();
    }
    utf8_offset
}

fn offset_to_utf16(content: &str, offset: usize) -> usize {
    let mut utf16_offset = 0;
    let mut utf8_count = 0;
    for ch in content.chars() {
        if utf8_count >= offset {
            break;
        }
        utf8_count += ch.len_utf8();
        utf16_offset += ch.len_utf16();
    }
    utf16_offset
}

fn prev_boundary(content: &str, offset: usize) -> usize {
    let mut o = offset.min(content.len());
    while o > 0 && !content.is_char_boundary(o) {
        o -= 1;
    }
    if o == 0 {
        return 0;
    }
    let mut p = o - 1;
    while p > 0 && !content.is_char_boundary(p) {
        p -= 1;
    }
    p
}

fn next_boundary(content: &str, offset: usize) -> usize {
    let mut o = offset.min(content.len());
    while o < content.len() && !content.is_char_boundary(o) {
        o += 1;
    }
    if o >= content.len() {
        return content.len();
    }
    let mut n = o + 1;
    while n < content.len() && !content.is_char_boundary(n) {
        n += 1;
    }
    n
}

// =====================================================================
// Single-line text input
// =====================================================================

pub struct TextInput {
    pub focus_handle: FocusHandle,
    pub content: SharedString,
    pub placeholder: SharedString,
    pub selected_range: Range<usize>,
    pub selection_reversed: bool,
    pub marked_range: Option<Range<usize>>,
    pub last_layout: Option<ShapedLine>,
    pub last_bounds: Option<Bounds<Pixels>>,
    pub is_selecting: bool,
    pub font_size: Pixels,
    pub line_height: Pixels,
    pub masked: bool,
    pub text_color: Hsla,
    pub placeholder_color: Hsla,
    pub caret_color: Hsla,
    pub selection_color: Hsla,
}

impl TextInput {
    pub fn new(cx: &mut Context<Self>, placeholder: &str, masked: bool) -> Self {
        TextInput {
            focus_handle: cx.focus_handle(),
            content: SharedString::new_static(""),
            placeholder: SharedString::from(placeholder.to_string()),
            selected_range: 0..0,
            selection_reversed: false,
            marked_range: None,
            last_layout: None,
            last_bounds: None,
            is_selecting: false,
            font_size: px(13.),
            line_height: px(20.),
            masked,
            text_color: theme::text().into(),
            placeholder_color: theme::faint().into(),
            caret_color: theme::accent_hi().into(),
            selection_color: theme::accent_line().into(),
        }
    }

    pub fn content(&self) -> String {
        self.content.to_string()
    }

    pub fn set_content(&mut self, text: impl Into<String>, window: &mut Window, cx: &mut Context<Self>) {
        let text: String = text.into().replace(['\n', '\r'], " ");
        let len = text.len();
        self.content = SharedString::from(text);
        self.selected_range = len..len;
        self.selection_reversed = false;
        self.marked_range = None;
        window.notify_text_input_changed(&self.focus_handle);
        cx.notify();
    }

    pub fn clear(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        self.set_content("", window, cx);
    }

    fn display_text(&self) -> SharedString {
        if self.masked {
            let n = self.content.chars().count();
            SharedString::from("\u{2022}".repeat(n))
        } else {
            self.content.clone()
        }
    }

    fn display_index(&self, content_byte: usize) -> usize {
        if !self.masked {
            return content_byte.min(self.content.len());
        }
        let clamped = content_byte.min(self.content.len());
        let chars = self.content[..clamped].chars().count();
        chars * '\u{2022}'.len_utf8()
    }

    fn content_index(&self, display_byte: usize) -> usize {
        if !self.masked {
            return display_byte.min(self.content.len());
        }
        let display = self.display_text();
        let clamped = display_byte.min(display.len());
        let n = display[..clamped].chars().count();
        self.content
            .char_indices()
            .nth(n)
            .map(|(i, _)| i)
            .unwrap_or(self.content.len())
    }

    fn left(&mut self, _: &Left, window: &mut Window, cx: &mut Context<Self>) {
        if self.selected_range.is_empty() {
            self.move_to(prev_boundary(&self.content, self.cursor_offset()), window, cx);
        } else {
            self.move_to(self.selected_range.start, window, cx);
        }
    }

    fn right(&mut self, _: &Right, window: &mut Window, cx: &mut Context<Self>) {
        if self.selected_range.is_empty() {
            self.move_to(next_boundary(&self.content, self.selected_range.end), window, cx);
        } else {
            self.move_to(self.selected_range.end, window, cx);
        }
    }

    fn select_left(&mut self, _: &SelectLeft, window: &mut Window, cx: &mut Context<Self>) {
        self.select_to(prev_boundary(&self.content, self.cursor_offset()), window, cx);
    }

    fn select_right(&mut self, _: &SelectRight, window: &mut Window, cx: &mut Context<Self>) {
        self.select_to(next_boundary(&self.content, self.selected_range.end), window, cx);
    }

    fn select_all(&mut self, _: &SelectAll, window: &mut Window, cx: &mut Context<Self>) {
        self.move_to(0, window, cx);
        self.select_to(self.content.len(), window, cx);
    }

    fn home(&mut self, _: &Home, window: &mut Window, cx: &mut Context<Self>) {
        self.move_to(0, window, cx);
    }

    fn end(&mut self, _: &End, window: &mut Window, cx: &mut Context<Self>) {
        self.move_to(self.content.len(), window, cx);
    }

    fn backspace(&mut self, _: &Backspace, window: &mut Window, cx: &mut Context<Self>) {
        if self.selected_range.is_empty() {
            let prev = prev_boundary(&self.content, self.cursor_offset());
            if self.cursor_offset() == prev {
                return;
            }
            self.select_to(prev, window, cx);
        }
        self.replace_text_in_range(None, "", window, cx);
    }

    fn delete(&mut self, _: &Delete, window: &mut Window, cx: &mut Context<Self>) {
        if self.selected_range.is_empty() {
            let next = next_boundary(&self.content, self.cursor_offset());
            if self.cursor_offset() == next {
                return;
            }
            self.select_to(next, window, cx);
        }
        self.replace_text_in_range(None, "", window, cx);
    }

    fn on_mouse_down(&mut self, event: &MouseDownEvent, window: &mut Window, cx: &mut Context<Self>) {
        self.is_selecting = true;
        window.request_virtual_keyboard();
        if event.modifiers.shift {
            self.select_to(self.index_for_mouse_position(event.position), window, cx);
        } else {
            self.move_to(self.index_for_mouse_position(event.position), window, cx);
        }
    }

    fn on_mouse_up(&mut self, _: &MouseUpEvent, _window: &mut Window, _cx: &mut Context<Self>) {
        self.is_selecting = false;
    }

    fn on_mouse_move(&mut self, event: &MouseMoveEvent, window: &mut Window, cx: &mut Context<Self>) {
        if self.is_selecting {
            self.select_to(self.index_for_mouse_position(event.position), window, cx);
        }
    }

    fn paste(&mut self, _: &Paste, window: &mut Window, cx: &mut Context<Self>) {
        if let Some(text) = cx.read_from_clipboard().and_then(|item| item.text()) {
            let cleaned: String = text.replace(['\n', '\r', '\t'], " ");
            self.replace_text_in_range(None, &cleaned, window, cx);
        }
    }

    fn copy(&mut self, _: &Copy, _: &mut Window, cx: &mut Context<Self>) {
        if !self.selected_range.is_empty() {
            cx.write_to_clipboard(ClipboardItem::new_string(
                self.content[self.selected_range.clone()].to_string(),
            ));
        }
    }

    fn cut(&mut self, _: &Cut, window: &mut Window, cx: &mut Context<Self>) {
        if !self.selected_range.is_empty() {
            cx.write_to_clipboard(ClipboardItem::new_string(
                self.content[self.selected_range.clone()].to_string(),
            ));
            self.replace_text_in_range(None, "", window, cx);
        }
    }

    fn move_to(&mut self, offset: usize, window: &Window, cx: &mut Context<Self>) {
        let offset = offset.min(self.content.len());
        self.selected_range = offset..offset;
        self.selection_reversed = false;
        window.notify_text_selection_changed(&self.focus_handle);
        cx.notify();
    }

    fn cursor_offset(&self) -> usize {
        if self.selection_reversed {
            self.selected_range.start
        } else {
            self.selected_range.end
        }
    }

    fn index_for_mouse_position(&self, position: Point<Pixels>) -> usize {
        if self.content.is_empty() {
            return 0;
        }
        let (Some(bounds), Some(line)) = (self.last_bounds.as_ref(), self.last_layout.as_ref()) else {
            return 0;
        };
        if position.y < bounds.top() {
            return 0;
        }
        if position.y > bounds.bottom() {
            return self.content.len();
        }
        let display_index = line.closest_index_for_x(position.x - bounds.left());
        self.content_index(display_index)
    }

    fn select_to(&mut self, offset: usize, window: &Window, cx: &mut Context<Self>) {
        let offset = offset.min(self.content.len());
        if self.selection_reversed {
            self.selected_range.start = offset;
        } else {
            self.selected_range.end = offset;
        }
        if self.selected_range.end < self.selected_range.start {
            self.selection_reversed = !self.selection_reversed;
            self.selected_range = self.selected_range.end..self.selected_range.start;
        }
        window.notify_text_selection_changed(&self.focus_handle);
        cx.notify();
    }

    fn range_to_utf16(&self, range: &Range<usize>) -> Range<usize> {
        offset_to_utf16(&self.content, range.start)..offset_to_utf16(&self.content, range.end)
    }

    fn range_from_utf16(&self, range_utf16: &Range<usize>) -> Range<usize> {
        offset_from_utf16(&self.content, range_utf16.start)..offset_from_utf16(&self.content, range_utf16.end)
    }
}

impl EntityInputHandler for TextInput {
    fn text_for_range(
        &mut self,
        range_utf16: Range<usize>,
        actual_range: &mut Option<Range<usize>>,
        _window: &mut Window,
        _cx: &mut Context<Self>,
    ) -> Option<String> {
        let range = self.range_from_utf16(&range_utf16);
        actual_range.replace(self.range_to_utf16(&range));
        Some(self.content[range].to_string())
    }

    fn selected_text_range(
        &mut self,
        _ignore_disabled_input: bool,
        _window: &mut Window,
        _cx: &mut Context<Self>,
    ) -> Option<UTF16Selection> {
        Some(UTF16Selection {
            range: self.range_to_utf16(&self.selected_range),
            reversed: self.selection_reversed,
        })
    }

    fn set_selected_text_range(
        &mut self,
        range_utf16: Range<usize>,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) {
        self.selected_range = self.range_from_utf16(&range_utf16);
        self.selection_reversed = false;
        window.notify_text_selection_changed(&self.focus_handle);
        cx.notify();
    }

    fn text_length_utf16(&mut self, _window: &mut Window, _cx: &mut Context<Self>) -> Option<usize> {
        Some(self.content.encode_utf16().count())
    }

    fn marked_text_range(&self, _window: &mut Window, _cx: &mut Context<Self>) -> Option<Range<usize>> {
        self.marked_range.as_ref().map(|range| self.range_to_utf16(range))
    }

    fn unmark_text(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        self.marked_range = None;
        window.notify_text_input_changed(&self.focus_handle);
        cx.notify();
    }

    fn replace_text_in_range(
        &mut self,
        range_utf16: Option<Range<usize>>,
        new_text: &str,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) {
        let range = range_utf16
            .as_ref()
            .map(|r| self.range_from_utf16(r))
            .or(self.marked_range.clone())
            .unwrap_or(self.selected_range.clone());
        let start = range.start.min(self.content.len());
        let end = range.end.min(self.content.len()).max(start);
        let insert: String = new_text.replace(['\n', '\r', '\t'], " ");
        let mut next = String::with_capacity(self.content.len() + insert.len());
        next.push_str(&self.content[..start]);
        next.push_str(&insert);
        next.push_str(&self.content[end..]);
        let caret = start + insert.len();
        self.content = SharedString::from(next);
        self.selected_range = caret..caret;
        self.selection_reversed = false;
        self.marked_range.take();
        window.notify_text_input_changed(&self.focus_handle);
        cx.notify();
    }

    fn replace_and_mark_text_in_range(
        &mut self,
        range_utf16: Option<Range<usize>>,
        new_text: &str,
        new_selected_range_utf16: Option<Range<usize>>,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) {
        let range = range_utf16
            .as_ref()
            .map(|r| self.range_from_utf16(r))
            .or(self.marked_range.clone())
            .unwrap_or(self.selected_range.clone());
        let start = range.start.min(self.content.len());
        let end = range.end.min(self.content.len()).max(start);
        let insert: String = new_text.replace(['\n', '\r', '\t'], " ");
        let mut next = String::with_capacity(self.content.len() + insert.len());
        next.push_str(&self.content[..start]);
        next.push_str(&insert);
        next.push_str(&self.content[end..]);
        self.content = SharedString::from(next);
        if !insert.is_empty() {
            self.marked_range = Some(start..start + insert.len());
        } else {
            self.marked_range = None;
        }
        let inserted_len = insert.len();
        self.selected_range = new_selected_range_utf16
            .map(|sel| {
                let s = start + sel.start.min(inserted_len);
                let e = start + sel.end.min(inserted_len);
                s..e.max(s)
            })
            .unwrap_or(start + inserted_len..start + inserted_len);
        self.selection_reversed = false;
        window.notify_text_input_changed(&self.focus_handle);
        cx.notify();
    }

    fn bounds_for_range(
        &mut self,
        range_utf16: Range<usize>,
        bounds: Bounds<Pixels>,
        _window: &mut Window,
        _cx: &mut Context<Self>,
    ) -> Option<Bounds<Pixels>> {
        let last_layout = self.last_layout.as_ref()?;
        if last_layout.text != self.display_text() {
            return None;
        }
        let range = self.range_from_utf16(&range_utf16);
        let ds = self.display_index(range.start);
        let de = self.display_index(range.end);
        Some(Bounds::from_corners(
            point(bounds.left() + last_layout.x_for_index(ds), bounds.top()),
            point(bounds.left() + last_layout.x_for_index(de), bounds.bottom()),
        ))
    }

    fn character_index_for_point(
        &mut self,
        point: Point<Pixels>,
        _window: &mut Window,
        _cx: &mut Context<Self>,
    ) -> Option<usize> {
        let line_point = self.last_bounds?.localize(&point)?;
        let last_layout = self.last_layout.as_ref()?;
        if last_layout.text != self.display_text() {
            return None;
        }
        let display_index = last_layout.closest_index_for_x(line_point.x);
        Some(offset_to_utf16(&self.content, self.content_index(display_index)))
    }
}

impl Focusable for TextInput {
    fn focus_handle(&self, _: &App) -> FocusHandle {
        self.focus_handle.clone()
    }
}

struct TextElement {
    input: Entity<TextInput>,
}

struct TextPrepaintState {
    line: Option<ShapedLine>,
    cursor: Option<PaintQuad>,
    selection: Option<PaintQuad>,
}

impl Element for TextElement {
    type RequestLayoutState = ();
    type PrepaintState = TextPrepaintState;

    fn id(&self) -> Option<ElementId> {
        None
    }

    fn source_location(&self) -> Option<&'static core::panic::Location<'static>> {
        None
    }

    fn request_layout(
        &mut self,
        _id: Option<&GlobalElementId>,
        _inspector_id: Option<&InspectorElementId>,
        window: &mut Window,
        cx: &mut App,
    ) -> (LayoutId, Self::RequestLayoutState) {
        let line_height = self.input.read(cx).line_height;
        let mut style = Style::default();
        style.size.width = relative(1.).into();
        style.size.height = line_height.into();
        (window.request_layout(style, [], cx), ())
    }

    fn prepaint(
        &mut self,
        _id: Option<&GlobalElementId>,
        _inspector_id: Option<&InspectorElementId>,
        bounds: Bounds<Pixels>,
        _request_layout: &mut Self::RequestLayoutState,
        window: &mut Window,
        cx: &mut App,
    ) -> Self::PrepaintState {
        let input = self.input.read(cx);
        let display_text = input.display_text();
        let text_color = if input.content.is_empty() {
            input.placeholder_color
        } else {
            input.text_color
        };
        let display_text = if input.content.is_empty() {
            input.placeholder.clone()
        } else {
            display_text
        };
        let font_size = input.font_size;
        let line_height = input.line_height;
        let cursor = input.cursor_offset();
        let selected_range = input.selected_range.clone();
        let marked_range = input.marked_range.clone();

        let run = TextRun {
            len: display_text.len(),
            font: font("Segoe UI"),
            color: text_color,
            background_color: None,
            underline: None,
            strikethrough: None,
        };
        let runs: Vec<TextRun> = if let Some(marked) = marked_range.as_ref() {
            let ms = input.display_index(marked.start);
            let me = input.display_index(marked.end);
            vec![
                TextRun { len: ms, ..run.clone() },
                TextRun {
                    len: me.saturating_sub(ms),
                    underline: Some(UnderlineStyle {
                        color: Some(run.color),
                        thickness: px(1.),
                        wavy: false,
                    }),
                    ..run.clone()
                },
                TextRun { len: display_text.len().saturating_sub(me), ..run.clone() },
            ]
            .into_iter()
            .filter(|r| r.len > 0)
            .collect()
        } else {
            vec![run]
        };

        let line = window
            .text_system()
            .shape_line(display_text, font_size, &runs, None);

        let cursor_display = input.display_index(cursor);
        let sel_start_display = input.display_index(selected_range.start);
        let sel_end_display = input.display_index(selected_range.end);

        let (selection, caret) = if selected_range.is_empty() || input.content.is_empty() {
            (
                None,
                Some(fill(
                    Bounds::new(
                        point(bounds.left() + line.x_for_index(cursor_display), bounds.top() + px(2.)),
                        size(px(2.), line_height - px(4.)),
                    ),
                    input.caret_color,
                )),
            )
        } else {
            (
                Some(fill(
                    Bounds::from_corners(
                        point(bounds.left() + line.x_for_index(sel_start_display), bounds.top()),
                        point(bounds.left() + line.x_for_index(sel_end_display), bounds.bottom()),
                    ),
                    input.selection_color,
                )),
                None,
            )
        };

        TextPrepaintState {
            line: Some(line),
            cursor: caret,
            selection,
        }
    }

    fn paint(
        &mut self,
        _id: Option<&GlobalElementId>,
        _inspector_id: Option<&InspectorElementId>,
        bounds: Bounds<Pixels>,
        _request_layout: &mut Self::RequestLayoutState,
        prepaint: &mut Self::PrepaintState,
        window: &mut Window,
        cx: &mut App,
    ) {
        let focus_handle = self.input.read(cx).focus_handle.clone();
        let line_height = self.input.read(cx).line_height;
        window.handle_input(
            &focus_handle,
            ElementInputHandler::new(bounds, self.input.clone()),
            cx,
        );
        if let Some(selection) = prepaint.selection.take() {
            window.paint_quad(selection);
        }
        let line = prepaint.line.take().unwrap();
        let _ = line.paint(bounds.origin, line_height, TextAlign::Left, None, window, cx);
        if focus_handle.is_focused(window)
            && let Some(cursor) = prepaint.cursor.take()
        {
            window.paint_quad(cursor);
        }
        self.input.update(cx, |input, _cx| {
            input.last_layout = Some(line);
            input.last_bounds = Some(bounds);
        });
    }
}

impl Render for TextInput {
    fn render(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        div()
            .flex()
            .w_full()
            .key_context("TextInput")
            .track_focus(&self.focus_handle)
            .cursor(CursorStyle::IBeam)
            .on_action(cx.listener(Self::backspace))
            .on_action(cx.listener(Self::delete))
            .on_action(cx.listener(Self::left))
            .on_action(cx.listener(Self::right))
            .on_action(cx.listener(Self::select_left))
            .on_action(cx.listener(Self::select_right))
            .on_action(cx.listener(Self::select_all))
            .on_action(cx.listener(Self::home))
            .on_action(cx.listener(Self::end))
            .on_action(cx.listener(Self::paste))
            .on_action(cx.listener(Self::cut))
            .on_action(cx.listener(Self::copy))
            .on_mouse_down(MouseButton::Left, cx.listener(Self::on_mouse_down))
            .on_mouse_up(MouseButton::Left, cx.listener(Self::on_mouse_up))
            .on_mouse_up_out(MouseButton::Left, cx.listener(Self::on_mouse_up))
            .on_mouse_move(cx.listener(Self::on_mouse_move))
            .child(TextElement { input: cx.entity() })
    }
}

// =====================================================================
// Multi-line Luau code editor
// =====================================================================

pub struct CodeEditor {
    pub focus_handle: FocusHandle,
    pub content: SharedString,
    pub placeholder: SharedString,
    pub selected_range: Range<usize>,
    pub selection_reversed: bool,
    pub marked_range: Option<Range<usize>>,
    pub last_lines: Vec<ShapedLine>,
    pub line_starts: Vec<usize>,
    pub last_bounds: Option<Bounds<Pixels>>,
    pub is_selecting: bool,
    pub font_size: Pixels,
    pub line_height: Pixels,
    pub scroll_handle: gpui::ScrollHandle,
    pub text_color: Hsla,
    pub caret_color: Hsla,
    pub selection_color: Hsla,
}

fn syn_color(kind: SynKind) -> Hsla {
    match kind {
        SynKind::Text => theme::text2().into(),
        SynKind::Keyword => theme::syn_kw().into(),
        SynKind::String => theme::syn_str().into(),
        SynKind::Number => theme::syn_num().into(),
        SynKind::Comment => theme::syn_com().into(),
        SynKind::Function => theme::syn_fn().into(),
        SynKind::Global => theme::syn_global().into(),
        SynKind::Punct => theme::syn_punct().into(),
    }
}

fn compute_line_starts(text: &str) -> Vec<usize> {
    let mut starts = vec![0usize];
    for (i, b) in text.bytes().enumerate() {
        if b == b'\n' {
            starts.push(i + 1);
        }
    }
    starts
}

impl CodeEditor {
    pub fn new(cx: &mut Context<Self>) -> Self {
        CodeEditor {
            focus_handle: cx.focus_handle(),
            content: SharedString::new_static(""),
            placeholder: SharedString::new_static(""),
            selected_range: 0..0,
            selection_reversed: false,
            marked_range: None,
            last_lines: Vec::new(),
            line_starts: vec![0],
            last_bounds: None,
            is_selecting: false,
            font_size: px(13.),
            line_height: px(20.),
            scroll_handle: gpui::ScrollHandle::new(),
            text_color: theme::text2().into(),
            caret_color: theme::accent_hi().into(),
            selection_color: theme::accent_line().into(),
        }
    }

    pub fn content(&self) -> String {
        self.content.to_string()
    }

    pub fn set_content(&mut self, text: impl Into<String>, window: &mut Window, cx: &mut Context<Self>) {
        let text: String = text.into().replace("\r\n", "\n").replace('\r', "\n");
        let len = text.len();
        self.content = SharedString::from(text);
        self.line_starts = compute_line_starts(&self.content);
        self.selected_range = 0..0;
        self.selection_reversed = false;
        self.marked_range = None;
        window.notify_text_input_changed(&self.focus_handle);
        cx.notify();
    }

    fn cursor_offset(&self) -> usize {
        if self.selection_reversed {
            self.selected_range.start
        } else {
            self.selected_range.end
        }
    }

    fn move_to(&mut self, offset: usize, window: &Window, cx: &mut Context<Self>) {
        let offset = offset.min(self.content.len());
        self.selected_range = offset..offset;
        self.selection_reversed = false;
        window.notify_text_selection_changed(&self.focus_handle);
        cx.notify();
    }

    fn select_to(&mut self, offset: usize, window: &Window, cx: &mut Context<Self>) {
        let offset = offset.min(self.content.len());
        if self.selection_reversed {
            self.selected_range.start = offset;
        } else {
            self.selected_range.end = offset;
        }
        if self.selected_range.end < self.selected_range.start {
            self.selection_reversed = !self.selection_reversed;
            self.selected_range = self.selected_range.end..self.selected_range.start;
        }
        window.notify_text_selection_changed(&self.focus_handle);
        cx.notify();
    }

    fn line_index_of(&self, offset: usize) -> usize {
        match self.line_starts.binary_search(&offset) {
            Ok(i) => i,
            Err(i) => i.saturating_sub(1),
        }
    }

    fn line_range(&self, line_idx: usize) -> (usize, usize) {
        let start = self.line_starts.get(line_idx).copied().unwrap_or(self.content.len());
        let end = self
            .line_starts
            .get(line_idx + 1)
            .map(|&s| s.saturating_sub(1))
            .unwrap_or(self.content.len());
        (start.min(self.content.len()), end.min(self.content.len()))
    }

    fn move_vertical(&mut self, delta: i32, select: bool, window: &Window, cx: &mut Context<Self>) {
        let cursor = self.cursor_offset();
        let line_idx = self.line_index_of(cursor);
        let (line_start, _) = self.line_range(line_idx);
        let col_chars = self.content[line_start..cursor].chars().count();
        let target_idx = (line_idx as i32 + delta).clamp(0, self.line_starts.len() as i32 - 1) as usize;
        let (target_start, target_end) = self.line_range(target_idx);
        let target_line = &self.content[target_start..target_end];
        let mut new_offset = target_end;
        let mut seen = 0usize;
        for (i, ch) in target_line.char_indices() {
            if seen >= col_chars {
                new_offset = target_start + i;
                break;
            }
            seen += 1;
            let _ = ch;
        }
        if col_chars >= target_line.chars().count() {
            new_offset = target_end;
        }
        if select {
            self.select_to(new_offset, window, cx);
        } else {
            self.move_to(new_offset, window, cx);
        }
    }

    fn left(&mut self, _: &Left, window: &mut Window, cx: &mut Context<Self>) {
        if self.selected_range.is_empty() {
            self.move_to(prev_boundary(&self.content, self.cursor_offset()), window, cx);
        } else {
            self.move_to(self.selected_range.start, window, cx);
        }
    }

    fn right(&mut self, _: &Right, window: &mut Window, cx: &mut Context<Self>) {
        if self.selected_range.is_empty() {
            self.move_to(next_boundary(&self.content, self.selected_range.end), window, cx);
        } else {
            self.move_to(self.selected_range.end, window, cx);
        }
    }

    fn select_left(&mut self, _: &SelectLeft, window: &mut Window, cx: &mut Context<Self>) {
        self.select_to(prev_boundary(&self.content, self.cursor_offset()), window, cx);
    }

    fn select_right(&mut self, _: &SelectRight, window: &mut Window, cx: &mut Context<Self>) {
        self.select_to(next_boundary(&self.content, self.selected_range.end), window, cx);
    }

    fn select_all(&mut self, _: &SelectAll, window: &mut Window, cx: &mut Context<Self>) {
        self.move_to(0, window, cx);
        self.select_to(self.content.len(), window, cx);
    }

    fn home(&mut self, _: &Home, window: &mut Window, cx: &mut Context<Self>) {
        let cursor = self.cursor_offset();
        let line_idx = self.line_index_of(cursor);
        let (line_start, _) = self.line_range(line_idx);
        self.move_to(line_start, window, cx);
    }

    fn end(&mut self, _: &End, window: &mut Window, cx: &mut Context<Self>) {
        let cursor = self.cursor_offset();
        let line_idx = self.line_index_of(cursor);
        let (_, line_end) = self.line_range(line_idx);
        self.move_to(line_end, window, cx);
    }

    fn up(&mut self, _: &Up, window: &mut Window, cx: &mut Context<Self>) {
        self.move_vertical(-1, false, window, cx);
    }

    fn down(&mut self, _: &Down, window: &mut Window, cx: &mut Context<Self>) {
        self.move_vertical(1, false, window, cx);
    }

    fn select_up(&mut self, _: &SelectUp, window: &mut Window, cx: &mut Context<Self>) {
        self.move_vertical(-1, true, window, cx);
    }

    fn select_down(&mut self, _: &SelectDown, window: &mut Window, cx: &mut Context<Self>) {
        self.move_vertical(1, true, window, cx);
    }

    fn backspace(&mut self, _: &Backspace, window: &mut Window, cx: &mut Context<Self>) {
        if self.selected_range.is_empty() {
            let prev = prev_boundary(&self.content, self.cursor_offset());
            if self.cursor_offset() == prev {
                return;
            }
            self.select_to(prev, window, cx);
        }
        self.replace_text_in_range(None, "", window, cx);
    }

    fn delete(&mut self, _: &Delete, window: &mut Window, cx: &mut Context<Self>) {
        if self.selected_range.is_empty() {
            let next = next_boundary(&self.content, self.cursor_offset());
            if self.cursor_offset() == next {
                return;
            }
            self.select_to(next, window, cx);
        }
        self.replace_text_in_range(None, "", window, cx);
    }

    fn newline(&mut self, _: &Newline, window: &mut Window, cx: &mut Context<Self>) {
        self.replace_text_in_range(None, "\n", window, cx);
    }

    fn tab(&mut self, _: &Tab, window: &mut Window, cx: &mut Context<Self>) {
        self.replace_text_in_range(None, "    ", window, cx);
    }

    fn paste(&mut self, _: &Paste, window: &mut Window, cx: &mut Context<Self>) {
        if let Some(text) = cx.read_from_clipboard().and_then(|item| item.text()) {
            let cleaned: String = text.replace("\r\n", "\n").replace('\r', "\n");
            self.replace_text_in_range(None, &cleaned, window, cx);
        }
    }

    fn copy(&mut self, _: &Copy, _: &mut Window, cx: &mut Context<Self>) {
        if !self.selected_range.is_empty() {
            cx.write_to_clipboard(ClipboardItem::new_string(
                self.content[self.selected_range.clone()].to_string(),
            ));
        }
    }

    fn cut(&mut self, _: &Cut, window: &mut Window, cx: &mut Context<Self>) {
        if !self.selected_range.is_empty() {
            cx.write_to_clipboard(ClipboardItem::new_string(
                self.content[self.selected_range.clone()].to_string(),
            ));
            self.replace_text_in_range(None, "", window, cx);
        }
    }

    fn on_mouse_down(&mut self, event: &MouseDownEvent, window: &mut Window, cx: &mut Context<Self>) {
        self.is_selecting = true;
        window.request_virtual_keyboard();
        if event.modifiers.shift {
            self.select_to(self.index_for_mouse_position(event.position), window, cx);
        } else {
            self.move_to(self.index_for_mouse_position(event.position), window, cx);
        }
    }

    fn on_mouse_up(&mut self, _: &MouseUpEvent, _window: &mut Window, _cx: &mut Context<Self>) {
        self.is_selecting = false;
    }

    fn on_mouse_move(&mut self, event: &MouseMoveEvent, window: &mut Window, cx: &mut Context<Self>) {
        if self.is_selecting {
            self.select_to(self.index_for_mouse_position(event.position), window, cx);
        }
    }

    fn index_for_mouse_position(&self, position: Point<Pixels>) -> usize {
        let Some(bounds) = self.last_bounds.as_ref() else {
            return 0;
        };
        if self.line_starts.is_empty() || self.last_lines.is_empty() {
            return 0;
        }
        let scroll_y = self.scroll_handle.offset().y;
        let y = position.y - bounds.top() + scroll_y;
        let line_idx = ((y / self.line_height) as f32).floor().max(0.0) as usize;
        let line_idx = line_idx.min(self.line_starts.len() - 1);
        let line = &self.last_lines[line_idx.min(self.last_lines.len() - 1)];
        let (line_start, line_end) = self.line_range(line_idx);
        let col = line.closest_index_for_x(position.x - bounds.left());
        (line_start + col).min(line_end)
    }

    fn range_to_utf16(&self, range: &Range<usize>) -> Range<usize> {
        offset_to_utf16(&self.content, range.start)..offset_to_utf16(&self.content, range.end)
    }

    fn range_from_utf16(&self, range_utf16: &Range<usize>) -> Range<usize> {
        offset_from_utf16(&self.content, range_utf16.start)..offset_from_utf16(&self.content, range_utf16.end)
    }
}

impl EntityInputHandler for CodeEditor {
    fn text_for_range(
        &mut self,
        range_utf16: Range<usize>,
        actual_range: &mut Option<Range<usize>>,
        _window: &mut Window,
        _cx: &mut Context<Self>,
    ) -> Option<String> {
        let range = self.range_from_utf16(&range_utf16);
        actual_range.replace(self.range_to_utf16(&range));
        Some(self.content[range].to_string())
    }

    fn selected_text_range(
        &mut self,
        _ignore_disabled_input: bool,
        _window: &mut Window,
        _cx: &mut Context<Self>,
    ) -> Option<UTF16Selection> {
        Some(UTF16Selection {
            range: self.range_to_utf16(&self.selected_range),
            reversed: self.selection_reversed,
        })
    }

    fn set_selected_text_range(
        &mut self,
        range_utf16: Range<usize>,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) {
        self.selected_range = self.range_from_utf16(&range_utf16);
        self.selection_reversed = false;
        window.notify_text_selection_changed(&self.focus_handle);
        cx.notify();
    }

    fn text_length_utf16(&mut self, _window: &mut Window, _cx: &mut Context<Self>) -> Option<usize> {
        Some(self.content.encode_utf16().count())
    }

    fn marked_text_range(&self, _window: &mut Window, _cx: &mut Context<Self>) -> Option<Range<usize>> {
        self.marked_range.as_ref().map(|range| self.range_to_utf16(range))
    }

    fn unmark_text(&mut self, window: &mut Window, cx: &mut Context<Self>) {
        self.marked_range = None;
        window.notify_text_input_changed(&self.focus_handle);
        cx.notify();
    }

    fn replace_text_in_range(
        &mut self,
        range_utf16: Option<Range<usize>>,
        new_text: &str,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) {
        let range = range_utf16
            .as_ref()
            .map(|r| self.range_from_utf16(r))
            .or(self.marked_range.clone())
            .unwrap_or(self.selected_range.clone());
        let start = range.start.min(self.content.len());
        let end = range.end.min(self.content.len()).max(start);
        let insert = new_text.replace("\r\n", "\n").replace('\r', "\n");
        let mut next = String::with_capacity(self.content.len() + insert.len());
        next.push_str(&self.content[..start]);
        next.push_str(&insert);
        next.push_str(&self.content[end..]);
        let caret = start + insert.len();
        self.content = SharedString::from(next);
        self.line_starts = compute_line_starts(&self.content);
        self.selected_range = caret..caret;
        self.selection_reversed = false;
        self.marked_range.take();
        window.notify_text_input_changed(&self.focus_handle);
        cx.notify();
    }

    fn replace_and_mark_text_in_range(
        &mut self,
        range_utf16: Option<Range<usize>>,
        new_text: &str,
        new_selected_range_utf16: Option<Range<usize>>,
        window: &mut Window,
        cx: &mut Context<Self>,
    ) {
        let range = range_utf16
            .as_ref()
            .map(|r| self.range_from_utf16(r))
            .or(self.marked_range.clone())
            .unwrap_or(self.selected_range.clone());
        let start = range.start.min(self.content.len());
        let end = range.end.min(self.content.len()).max(start);
        let insert = new_text.replace("\r\n", "\n").replace('\r', "\n");
        let mut next = String::with_capacity(self.content.len() + insert.len());
        next.push_str(&self.content[..start]);
        next.push_str(&insert);
        next.push_str(&self.content[end..]);
        self.content = SharedString::from(next);
        self.line_starts = compute_line_starts(&self.content);
        if !insert.is_empty() {
            self.marked_range = Some(start..start + insert.len());
        } else {
            self.marked_range = None;
        }
        let inserted_len = insert.len();
        self.selected_range = new_selected_range_utf16
            .map(|sel| {
                let s = start + sel.start.min(inserted_len);
                let e = start + sel.end.min(inserted_len);
                s..e.max(s)
            })
            .unwrap_or(start + inserted_len..start + inserted_len);
        self.selection_reversed = false;
        window.notify_text_input_changed(&self.focus_handle);
        cx.notify();
    }

    fn bounds_for_range(
        &mut self,
        range_utf16: Range<usize>,
        bounds: Bounds<Pixels>,
        _window: &mut Window,
        _cx: &mut Context<Self>,
    ) -> Option<Bounds<Pixels>> {
        if self.last_lines.is_empty() {
            return None;
        }
        let range = self.range_from_utf16(&range_utf16);
        let line_idx = self.line_index_of(range.start);
        let line = self.last_lines.get(line_idx)?;
        let (line_start, _) = self.line_range(line_idx);
        let x1 = line.x_for_index(range.start.saturating_sub(line_start).min(line.len()));
        let x2 = line.x_for_index(range.end.saturating_sub(line_start).min(line.len()));
        let top = bounds.top() + self.line_height * line_idx as f32;
        Some(Bounds::from_corners(
            point(bounds.left() + x1, top),
            point(bounds.left() + x2, top + self.line_height),
        ))
    }

    fn character_index_for_point(
        &mut self,
        point: Point<Pixels>,
        _window: &mut Window,
        _cx: &mut Context<Self>,
    ) -> Option<usize> {
        let bounds = self.last_bounds?;
        let local = bounds.localize(&point)?;
        let _ = local;
        let index = self.index_for_mouse_position(point);
        Some(offset_to_utf16(&self.content, index))
    }
}

impl Focusable for CodeEditor {
    fn focus_handle(&self, _: &App) -> FocusHandle {
        self.focus_handle.clone()
    }
}

struct CodeEditorElement {
    editor: Entity<CodeEditor>,
}

struct CodePrepaintState {
    lines: Vec<ShapedLine>,
    line_starts: Vec<usize>,
    selections: Vec<PaintQuad>,
    cursor: Option<PaintQuad>,
}

impl Element for CodeEditorElement {
    type RequestLayoutState = ();
    type PrepaintState = CodePrepaintState;

    fn id(&self) -> Option<ElementId> {
        None
    }

    fn source_location(&self) -> Option<&'static core::panic::Location<'static>> {
        None
    }

    fn request_layout(
        &mut self,
        _id: Option<&GlobalElementId>,
        _inspector_id: Option<&InspectorElementId>,
        window: &mut Window,
        cx: &mut App,
    ) -> (LayoutId, Self::RequestLayoutState) {
        let editor = self.editor.read(cx);
        let line_count = editor.line_starts.len().max(1);
        let mut style = Style::default();
        style.size.width = relative(1.).into();
        style.size.height = (editor.line_height * (line_count as f32 + 1.0)).into();
        (window.request_layout(style, [], cx), ())
    }

    fn prepaint(
        &mut self,
        _id: Option<&GlobalElementId>,
        _inspector_id: Option<&InspectorElementId>,
        bounds: Bounds<Pixels>,
        _request_layout: &mut Self::RequestLayoutState,
        window: &mut Window,
        cx: &mut App,
    ) -> Self::PrepaintState {
        let editor = self.editor.read(cx);
        let content = editor.content.clone();
        let tokens = tokenize(&content);
        let line_starts = editor.line_starts.clone();
        let line_height = editor.line_height;
        let font_size = editor.font_size;
        let selected_range = editor.selected_range.clone();
        let cursor = editor.cursor_offset();

        let mono = font("Cascadia Mono");
        let mut shaped: Vec<ShapedLine> = Vec::with_capacity(line_starts.len());
        let mut selections: Vec<PaintQuad> = Vec::new();
        let mut cursor_quad: Option<PaintQuad> = None;

        let mut token_idx = 0usize;
        for (line_idx, &line_start) in line_starts.iter().enumerate() {
            let line_end = line_starts
                .get(line_idx + 1)
                .map(|&s| s.saturating_sub(1))
                .unwrap_or(content.len());
            let line_text: SharedString = SharedString::from(content[line_start..line_end].to_string());

            while token_idx < tokens.len() && tokens[token_idx].end <= line_start {
                token_idx += 1;
            }
            let mut runs: Vec<TextRun> = Vec::new();
            let mut ti = token_idx;
            while ti < tokens.len() && tokens[ti].start < line_end {
                let tok = &tokens[ti];
                let s = tok.start.max(line_start);
                let e = tok.end.min(line_end);
                if e > s {
                    runs.push(TextRun {
                        len: e - s,
                        font: mono.clone(),
                        color: syn_color(tok.kind),
                        background_color: None,
                        underline: None,
                        strikethrough: None,
                    });
                }
                ti += 1;
            }
            if line_text.is_empty() {
                runs.clear();
            }
            let line = window
                .text_system()
                .shape_line(line_text, font_size, &runs, None);

            let top = bounds.top() + line_height * line_idx as f32;

            // selection slice on this line
            if !selected_range.is_empty() {
                let s = selected_range.start.max(line_start);
                let e = selected_range.end.min(line_end);
                if e > s {
                    let x1 = line.x_for_index(s - line_start);
                    let x2 = line.x_for_index(e - line_start);
                    selections.push(fill(
                        Bounds::from_corners(
                            point(bounds.left() + x1, top),
                            point(bounds.left() + x2, top + line_height),
                        ),
                        editor.selection_color,
                    ));
                } else if selected_range.start <= line_end && selected_range.end > line_end && line_idx + 1 < line_starts.len() {
                    // selection includes the newline at the end of this line
                    let x1 = line.x_for_index(line.len());
                    selections.push(fill(
                        Bounds::from_corners(
                            point(bounds.left() + x1, top),
                            point(bounds.left() + x1 + px(6.), top + line_height),
                        ),
                        editor.selection_color,
                    ));
                }
            }

            if cursor >= line_start && cursor <= line_end {
                let x = line.x_for_index((cursor - line_start).min(line.len()));
                cursor_quad = Some(fill(
                    Bounds::new(
                        point(bounds.left() + x, top + px(2.)),
                        size(px(2.), line_height - px(4.)),
                    ),
                    editor.caret_color,
                ));
            }

            shaped.push(line);
        }

        CodePrepaintState {
            lines: shaped,
            line_starts,
            selections,
            cursor: cursor_quad,
        }
    }

    fn paint(
        &mut self,
        _id: Option<&GlobalElementId>,
        _inspector_id: Option<&InspectorElementId>,
        bounds: Bounds<Pixels>,
        _request_layout: &mut Self::RequestLayoutState,
        prepaint: &mut Self::PrepaintState,
        window: &mut Window,
        cx: &mut App,
    ) {
        let focus_handle = self.editor.read(cx).focus_handle.clone();
        let line_height = self.editor.read(cx).line_height;
        window.handle_input(
            &focus_handle,
            ElementInputHandler::new(bounds, self.editor.clone()),
            cx,
        );
        for sel in prepaint.selections.drain(..) {
            window.paint_quad(sel);
        }
        for (i, line) in prepaint.lines.iter().enumerate() {
            let origin = point(bounds.left(), bounds.top() + line_height * i as f32);
            let _ = line.paint(origin, line_height, TextAlign::Left, None, window, cx);
        }
        if focus_handle.is_focused(window)
            && let Some(cursor) = prepaint.cursor.take()
        {
            window.paint_quad(cursor);
        }
        let lines = std::mem::take(&mut prepaint.lines);
        let line_starts = std::mem::take(&mut prepaint.line_starts);
        self.editor.update(cx, |editor, _cx| {
            editor.last_lines = lines;
            editor.line_starts = line_starts;
            editor.last_bounds = Some(bounds);
        });
    }
}

impl Render for CodeEditor {
    fn render(&mut self, _window: &mut Window, cx: &mut Context<Self>) -> impl IntoElement {
        div()
            .flex()
            .flex_col()
            .w_full()
            .key_context("CodeEditor")
            .track_focus(&self.focus_handle)
            .cursor(CursorStyle::IBeam)
            .on_action(cx.listener(Self::backspace))
            .on_action(cx.listener(Self::delete))
            .on_action(cx.listener(Self::left))
            .on_action(cx.listener(Self::right))
            .on_action(cx.listener(Self::select_left))
            .on_action(cx.listener(Self::select_right))
            .on_action(cx.listener(Self::select_all))
            .on_action(cx.listener(Self::home))
            .on_action(cx.listener(Self::end))
            .on_action(cx.listener(Self::up))
            .on_action(cx.listener(Self::down))
            .on_action(cx.listener(Self::select_up))
            .on_action(cx.listener(Self::select_down))
            .on_action(cx.listener(Self::newline))
            .on_action(cx.listener(Self::tab))
            .on_action(cx.listener(Self::paste))
            .on_action(cx.listener(Self::cut))
            .on_action(cx.listener(Self::copy))
            .on_mouse_down(MouseButton::Left, cx.listener(Self::on_mouse_down))
            .on_mouse_up(MouseButton::Left, cx.listener(Self::on_mouse_up))
            .on_mouse_up_out(MouseButton::Left, cx.listener(Self::on_mouse_up))
            .on_mouse_move(cx.listener(Self::on_mouse_move))
            .child(CodeEditorElement { editor: cx.entity() })
    }
}

// Keep unused import warnings quiet for items only used in specific cfgs.
#[allow(dead_code)]
fn _unused(_: StyledText, _: Hsla, _: fn() -> gpui::Rgba) {
    let _ = hsla;
}
