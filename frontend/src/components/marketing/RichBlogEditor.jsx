import { useRef, useState, useEffect } from 'react';
import { Button } from '@/components/ui/button';
import { Textarea } from '@/components/ui/textarea';
import {
  Bold, Italic, Underline, List, ListOrdered, AlignLeft, AlignCenter,
  AlignRight, Link2, Table, Code, Undo2, Redo2, RemoveFormatting,
} from 'lucide-react';

export default function RichBlogEditor({ value = '', onChange }) {
  const editorRef = useRef(null);
  const [codeMode, setCodeMode] = useState(false);

  useEffect(() => {
    if (!codeMode && editorRef.current && editorRef.current.innerHTML !== (value || '')) {
      editorRef.current.innerHTML = value || '';
    }
  }, [value, codeMode]);

  const exec = (cmd, arg = null) => {
    if (codeMode) return;
    editorRef.current?.focus();
    document.execCommand(cmd, false, arg);
    if (onChange && editorRef.current) {
      onChange(editorRef.current.innerHTML);
    }
  };

  const insertLink = () => {
    const url = window.prompt('Enter URL (https://...)');
    if (url) exec('createLink', url);
  };

  const insertTable = () => {
    const html = '<table class="table-auto table-bordered" style="width:100%;border-collapse:collapse;border:1px solid #cbd5e1;margin:8px 0;"><thead><tr><th style="border:1px solid #cbd5e1;padding:6px;background:#f8fafc;">Column 1</th><th style="border:1px solid #cbd5e1;padding:6px;background:#f8fafc;">Column 2</th></tr></thead><tbody><tr><td style="border:1px solid #cbd5e1;padding:6px;">Value 1</td><td style="border:1px solid #cbd5e1;padding:6px;">Value 2</td></tr></tbody></table><p><br></p>';
    exec('insertHTML', html);
  };

  return (
    <div className="border border-slate-300 rounded-lg overflow-hidden bg-white">
      {/* TinyMCE-style Toolbar */}
      <div className="flex flex-wrap items-center gap-1 p-1.5 bg-slate-50 border-b border-slate-200">
        <select
          className="h-7 text-xs border border-slate-300 rounded px-1.5 bg-white"
          defaultValue="p"
          disabled={codeMode}
          onChange={(e) => exec('formatBlock', e.target.value)}
          title="Block Format"
        >
          <option value="p">Paragraph</option>
          <option value="h1">Heading 1</option>
          <option value="h2">Heading 2</option>
          <option value="h3">Heading 3</option>
          <option value="h4">Heading 4</option>
          <option value="h5">Heading 5</option>
          <option value="h6">Heading 6</option>
        </select>

        <select
          className="h-7 text-xs border border-slate-300 rounded px-1.5 bg-white"
          defaultValue="Poppins,sans-serif"
          disabled={codeMode}
          onChange={(e) => exec('fontName', e.target.value)}
          title="Font Family"
        >
          <option value="Poppins,sans-serif">Poppins</option>
          <option value="Arial,sans-serif">Arial</option>
          <option value="Calibri,sans-serif">Calibri</option>
          <option value="Times New Roman,serif">Times New Roman</option>
        </select>

        <select
          className="h-7 text-xs border border-slate-300 rounded px-1.5 bg-white"
          defaultValue="3"
          disabled={codeMode}
          onChange={(e) => exec('fontSize', e.target.value)}
          title="Font Size"
        >
          <option value="2">12pt</option>
          <option value="3">14pt</option>
          <option value="4">16pt</option>
          <option value="5">20pt</option>
          <option value="6">24pt</option>
          <option value="7">32pt</option>
        </select>

        <div className="h-5 w-px bg-slate-300 mx-0.5" />

        <Button type="button" size="sm" variant="ghost" className="h-7 w-7 p-0" disabled={codeMode} onClick={() => exec('undo')} title="Undo"><Undo2 className="h-3.5 w-3.5" /></Button>
        <Button type="button" size="sm" variant="ghost" className="h-7 w-7 p-0" disabled={codeMode} onClick={() => exec('redo')} title="Redo"><Redo2 className="h-3.5 w-3.5" /></Button>

        <div className="h-5 w-px bg-slate-300 mx-0.5" />

        <Button type="button" size="sm" variant="ghost" className="h-7 w-7 p-0" disabled={codeMode} onClick={() => exec('bold')} title="Bold"><Bold className="h-3.5 w-3.5" /></Button>
        <Button type="button" size="sm" variant="ghost" className="h-7 w-7 p-0" disabled={codeMode} onClick={() => exec('italic')} title="Italic"><Italic className="h-3.5 w-3.5" /></Button>
        <Button type="button" size="sm" variant="ghost" className="h-7 w-7 p-0" disabled={codeMode} onClick={() => exec('underline')} title="Underline"><Underline className="h-3.5 w-3.5" /></Button>

        <input
          type="color"
          className="h-7 w-7 p-0.5 border border-slate-300 rounded cursor-pointer bg-white"
          disabled={codeMode}
          defaultValue="#1e293b"
          onChange={(e) => exec('foreColor', e.target.value)}
          title="Text Color"
        />

        <div className="h-5 w-px bg-slate-300 mx-0.5" />

        <Button type="button" size="sm" variant="ghost" className="h-7 w-7 p-0" disabled={codeMode} onClick={() => exec('justifyLeft')} title="Align Left"><AlignLeft className="h-3.5 w-3.5" /></Button>
        <Button type="button" size="sm" variant="ghost" className="h-7 w-7 p-0" disabled={codeMode} onClick={() => exec('justifyCenter')} title="Align Center"><AlignCenter className="h-3.5 w-3.5" /></Button>
        <Button type="button" size="sm" variant="ghost" className="h-7 w-7 p-0" disabled={codeMode} onClick={() => exec('justifyRight')} title="Align Right"><AlignRight className="h-3.5 w-3.5" /></Button>

        <div className="h-5 w-px bg-slate-300 mx-0.5" />

        <Button type="button" size="sm" variant="ghost" className="h-7 w-7 p-0" disabled={codeMode} onClick={() => exec('insertUnorderedList')} title="Bullet List"><List className="h-3.5 w-3.5" /></Button>
        <Button type="button" size="sm" variant="ghost" className="h-7 w-7 p-0" disabled={codeMode} onClick={() => exec('insertOrderedList')} title="Numbered List"><ListOrdered className="h-3.5 w-3.5" /></Button>
        <Button type="button" size="sm" variant="ghost" className="h-7 w-7 p-0" disabled={codeMode} onClick={insertLink} title="Insert Link"><Link2 className="h-3.5 w-3.5" /></Button>
        <Button type="button" size="sm" variant="ghost" className="h-7 w-7 p-0" disabled={codeMode} onClick={insertTable} title="Insert Table"><Table className="h-3.5 w-3.5" /></Button>
        <Button type="button" size="sm" variant="ghost" className="h-7 w-7 p-0" disabled={codeMode} onClick={() => exec('removeFormat')} title="Clear Formatting"><RemoveFormatting className="h-3.5 w-3.5" /></Button>

        <Button
          type="button"
          size="sm"
          variant={codeMode ? 'default' : 'outline'}
          className={`h-7 px-2 text-xs ml-auto ${codeMode ? 'bg-slate-800 text-white' : ''}`}
          onClick={() => setCodeMode(!codeMode)}
        >
          <Code className="h-3.5 w-3.5 mr-1" /> {codeMode ? 'Visual' : 'HTML Code'}
        </Button>
      </div>

      {codeMode ? (
        <Textarea
          rows={14}
          value={value}
          onChange={(e) => onChange(e.target.value)}
          className="border-0 rounded-none font-mono text-xs focus-visible:ring-0"
          placeholder="<p>Write or paste HTML...</p>"
        />
      ) : (
        <div
          ref={editorRef}
          contentEditable
          suppressContentEditableWarning
          onInput={(e) => onChange(e.currentTarget.innerHTML)}
          className="min-h-[300px] max-h-[450px] overflow-y-auto p-4 text-sm leading-relaxed focus:outline-none prose max-w-none"
          style={{ fontFamily: 'Poppins, Arial, sans-serif' }}
        />
      )}
    </div>
  );
}
