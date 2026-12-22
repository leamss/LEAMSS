import React, { useEffect, useRef, useState } from 'react';
import {
  Bold,
  Italic,
  Underline,
  List,
  ListOrdered,
  Link2,
  Image as ImageIcon,
  Code,
  Eye,
  Smile,
  MousePointerClick,
  AlignLeft,
  AlignCenter,
} from 'lucide-react';

const EMAIL_EMOJIS = ['👋', '🎉', '✨', '🔥', '✅', '📄', '🎓', '✈️', '🇦🇺', '🇨🇦', '🇬🇧', '📞', '💬', '👇', '👉', '⏰', '💼', '🏆', '🙏', '🚀', '📌', '💡', '📢', '❤️'];

function plainTextToHtml(text) {
  const s = String(text || '');
  if (!s.trim()) return '';
  if (/<[a-z][\s\S]*>/i.test(s)) return s;
  return s
    .split(/\n\n+/)
    .map((p) => `<p>${p.replace(/\n/g, '<br/>')}</p>`)
    .join('');
}

export default function RichEmailEditor({ value, onChange, placeholders = [] }) {
  const editorRef = useRef(null);
  const [sourceMode, setSourceMode] = useState(false);
  const [showEmojis, setShowEmojis] = useState(false);

  // Sync external preset/reset changes into contentEditable
  useEffect(() => {
    if (!sourceMode && editorRef.current) {
      const html = plainTextToHtml(value);
      if (editorRef.current.innerHTML !== html && document.activeElement !== editorRef.current) {
        editorRef.current.innerHTML = html;
      }
    }
  }, [value, sourceMode]);

  const emitVisualChange = () => {
    if (editorRef.current) {
      onChange(editorRef.current.innerHTML);
    }
  };

  const exec = (cmd, arg = null) => {
    if (sourceMode) return;
    editorRef.current?.focus();
    document.execCommand(cmd, false, arg);
    emitVisualChange();
  };

  const insertHtml = (html) => {
    if (sourceMode) {
      onChange(`${value || ''}${html}`);
      return;
    }
    editorRef.current?.focus();
    document.execCommand('insertHTML', false, html);
    emitVisualChange();
  };

  const handleInsertLink = () => {
    const url = window.prompt('Enter Link URL:', 'https://app.leamss.com');
    if (!url) return;
    const text = window.prompt('Link Display Text:', 'Visit LEAMSS Portal') || url;
    insertHtml(`<a href="${url}" style="color:#2a777a;text-decoration:underline;">${text}</a>`);
  };

  const handleInsertButton = () => {
    const label = window.prompt('Button Label:', 'Book Free Consultation');
    if (!label) return;
    const url = window.prompt('Button URL:', 'https://app.leamss.com/start');
    if (!url) return;
    insertHtml(
      `<p style="margin:16px 0;"><a href="${url}" style="display:inline-block;background:#2a777a;color:#ffffff;padding:10px 20px;border-radius:8px;text-decoration:none;font-weight:600;font-size:14px;">${label}</a></p>`
    );
  };

  const handleInsertImage = () => {
    const url = window.prompt('Enter Image URL (JPG / PNG / WebP):', 'https://');
    if (!url || url === 'https://') return;
    insertHtml(`<p style="margin:12px 0;"><img src="${url}" alt="Campaign Banner" style="max-width:100%;border-radius:8px;" /></p>`);
  };

  return (
    <div className="border border-slate-200 rounded-lg overflow-hidden bg-white">
      {/* Formatting Toolbar */}
      <div className="flex flex-wrap items-center gap-1 px-2 py-1.5 bg-slate-50 border-b border-slate-200">
        {!sourceMode && (
          <>
            <button type="button" onClick={() => exec('bold')} title="Bold" className="p-1.5 rounded hover:bg-white text-slate-700"><Bold className="h-3.5 w-3.5" /></button>
            <button type="button" onClick={() => exec('italic')} title="Italic" className="p-1.5 rounded hover:bg-white text-slate-700"><Italic className="h-3.5 w-3.5" /></button>
            <button type="button" onClick={() => exec('underline')} title="Underline" className="p-1.5 rounded hover:bg-white text-slate-700"><Underline className="h-3.5 w-3.5" /></button>
            <span className="h-4 w-px bg-slate-200 mx-0.5" />
            <button type="button" onClick={() => exec('formatBlock', 'H2')} title="Heading" className="px-1.5 py-0.5 rounded hover:bg-white text-xs font-bold text-slate-700">H2</button>
            <button type="button" onClick={() => exec('formatBlock', 'H3')} title="Subheading" className="px-1.5 py-0.5 rounded hover:bg-white text-xs font-semibold text-slate-700">H3</button>
            <button type="button" onClick={() => exec('formatBlock', 'P')} title="Paragraph" className="px-1.5 py-0.5 rounded hover:bg-white text-xs text-slate-700">P</button>
            <span className="h-4 w-px bg-slate-200 mx-0.5" />
            <button type="button" onClick={() => exec('insertUnorderedList')} title="Bullet List" className="p-1.5 rounded hover:bg-white text-slate-700"><List className="h-3.5 w-3.5" /></button>
            <button type="button" onClick={() => exec('insertOrderedList')} title="Numbered List" className="p-1.5 rounded hover:bg-white text-slate-700"><ListOrdered className="h-3.5 w-3.5" /></button>
            <button type="button" onClick={() => exec('justifyLeft')} title="Align Left" className="p-1.5 rounded hover:bg-white text-slate-700"><AlignLeft className="h-3.5 w-3.5" /></button>
            <button type="button" onClick={() => exec('justifyCenter')} title="Align Center" className="p-1.5 rounded hover:bg-white text-slate-700"><AlignCenter className="h-3.5 w-3.5" /></button>
            <span className="h-4 w-px bg-slate-200 mx-0.5" />
            <button type="button" onClick={handleInsertLink} title="Insert Link" className="p-1.5 rounded hover:bg-white text-slate-700"><Link2 className="h-3.5 w-3.5" /></button>
            <button type="button" onClick={handleInsertImage} title="Insert Image" className="p-1.5 rounded hover:bg-white text-slate-700"><ImageIcon className="h-3.5 w-3.5" /></button>
            <button type="button" onClick={handleInsertButton} title="Insert CTA Button" className="px-2 py-1 rounded hover:bg-white text-[11px] font-medium text-[#2a777a] border border-[#2a777a]/30 bg-white flex items-center gap-1">
              <MousePointerClick className="h-3 w-3" /> CTA Button
            </button>
          </>
        )}

        <button
          type="button"
          onClick={() => setShowEmojis((s) => !s)}
          title="Emoji Keyboard"
          className={`p-1.5 rounded hover:bg-white text-slate-700 ${showEmojis ? 'bg-white shadow-xs' : ''}`}
        >
          <Smile className="h-3.5 w-3.5" />
        </button>

        <div className="ml-auto flex items-center gap-1">
          <button
            type="button"
            onClick={() => setSourceMode((m) => !m)}
            className="px-2 py-1 rounded text-[11px] font-medium border border-slate-200 bg-white hover:bg-slate-100 text-slate-700 flex items-center gap-1"
          >
            {sourceMode ? <><Eye className="h-3 w-3" /> Visual Editor</> : <><Code className="h-3 w-3" /> HTML</>}
          </button>
        </div>
      </div>

      {/* Variables & Emoji Row */}
      <div className="px-2.5 py-1.5 bg-slate-50/50 border-b border-slate-100 flex flex-wrap items-center gap-1">
        {placeholders.map((ph) => (
          <button
            key={ph.token}
            type="button"
            onClick={() => insertHtml(ph.token)}
            className="text-[11px] px-2 py-0.5 rounded bg-white hover:bg-[#2a777a]/10 text-slate-700 hover:text-[#2a777a] border border-slate-200"
          >
            +{ph.label}
          </button>
        ))}
      </div>

      {showEmojis && (
        <div className="px-2.5 py-1.5 bg-white border-b border-slate-100 flex flex-wrap gap-1">
          {EMAIL_EMOJIS.map((em) => (
            <button
              key={em}
              type="button"
              onClick={() => insertHtml(em)}
              className="hover:bg-slate-100 rounded px-1 text-sm"
            >
              {em}
            </button>
          ))}
        </div>
      )}

      {/* Editor Area */}
      {sourceMode ? (
        <textarea
          rows={11}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          placeholder="Write HTML or plain text..."
          className="w-full p-3 text-xs font-mono text-slate-800 focus:outline-none min-h-[240px]"
        />
      ) : (
        <div
          ref={editorRef}
          contentEditable
          suppressContentEditableWarning
          onInput={emitVisualChange}
          className="p-3.5 text-sm text-slate-800 min-h-[240px] max-h-[420px] overflow-y-auto focus:outline-none prose prose-sm max-w-none"
        />
      )}
    </div>
  );
}
