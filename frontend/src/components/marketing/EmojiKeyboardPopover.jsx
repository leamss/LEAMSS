import React, { useState } from 'react';
import { Smile } from 'lucide-react';

export const EMOJI_CATEGORIES = [
  {
    id: 'smileys',
    label: '😀 Smileys',
    emojis: [
      '😀', '😃', '😄', '😁', '😆', '😅', '😂', '🤣', '😊', '😇',
      '🙂', '😉', '😌', '😍', '🥰', '😘', '😋', '😎', '🤩', '🥳',
      '🤔', '🤗', '🤝', '🙌', '👏', '👍', '👎', '👌', '✌️', '🤞',
      '👋', '🙏', '💪', '🫶', '❤️', '🧡', '💛', '💚', '💙', '💜',
    ],
  },
  {
    id: 'business',
    label: '💼 Business & Edu',
    emojis: [
      '💼', '📄', '📃', '📑', '📊', '📈', '📉', '📋', '📌', '📍',
      '📎', '✏️', '🖊️', '📝', '🎓', '🏫', '📚', '📖', '💡', '🔍',
      '💻', '🖥️', '📱', '☎️', '📞', '📧', '📩', '💬', '🗣️', '📢',
      '📣', '🔔', '⏰', '📅', '🗓️', '💰', '💵', '💳', '🏆', '🥇',
    ],
  },
  {
    id: 'travel',
    label: '✈️ Travel & Flags',
    emojis: [
      '✈️', '🛫', '🛬', '🌍', '🌎', '🌏', '🗺️', '🧭', '🛂', '🧳',
      '🏨', '🏠', '🏛️', '🗽', '🗼', '🇦🇺', '🇨🇦', '🇬🇧', '🇺🇸', '🇩🇪',
      '🇳🇿', '🇮🇳', '🇦🇪', '🇸🇬', '🇫🇷', '🇮🇪', '🇳🇱', '🇯🇵', '🇮🇹', '🇪🇸',
    ],
  },
  {
    id: 'celebration',
    label: '🎉 Promo & Symbols',
    emojis: [
      '🎉', '🎊', '✨', '🌟', '⭐', '🔥', '💥', '🚀', '⚡', '💯',
      '✅', '☑️', '✔️', '❌', '⚠️', '❗', '❓', '➡️', '⬅️', '⬆️',
      '⬇️', '👉', '👈', '👆', '👇', '🔗', '🔒', '🔓', '🆕', '🆓',
      '🎁', '🎀', '🎈', '🪔', '🌺', '🌸', '☀️', '🌈', '💎', '👑',
    ],
  },
];

const UNICODE_OFFSETS = {
  sans_bold: { upper: 0x1d5d4, lower: 0x1d5ee, digit: 0x1d7ec },
  serif_bold: { upper: 0x1d400, lower: 0x1d41a, digit: 0x1d7ce },
  italic: { upper: 0x1d608, lower: 0x1d622, digit: null },
  mono: { upper: 0x1d670, lower: 0x1d68a, digit: 0x1d7f6 },
};

export function toUnicodeFont(text, styleKey) {
  const cfg = UNICODE_OFFSETS[styleKey];
  if (!cfg) return text;
  return Array.from(String(text || ''))
    .map((ch) => {
      const code = ch.charCodeAt(0);
      if (code >= 65 && code <= 90) return String.fromCodePoint(cfg.upper + (code - 65));
      if (code >= 97 && code <= 122) return String.fromCodePoint(cfg.lower + (code - 97));
      if (cfg.digit && code >= 48 && code <= 57) return String.fromCodePoint(cfg.digit + (code - 48));
      return ch;
    })
    .join('');
}

export default function EmojiKeyboardPopover({ onSelect, buttonLabel = 'Emojis', compact = false, align = 'right' }) {
  const [open, setOpen] = useState(false);
  const [catId, setCatId] = useState('smileys');

  const activeCat = EMOJI_CATEGORIES.find((c) => c.id === catId) || EMOJI_CATEGORIES[0];

  return (
    <div className="relative inline-block">
      <button
        type="button"
        onClick={() => setOpen((o) => !o)}
        className={`inline-flex items-center gap-1 rounded border border-slate-200 bg-white hover:bg-slate-100 text-slate-700 ${
          compact ? 'px-1.5 py-0.5 text-[10px]' : 'px-2 py-1 text-[11px] font-medium'
        }`}
        title="Open Full Emoji Keyboard"
      >
        <Smile className="h-3.5 w-3.5 text-amber-500" />
        {buttonLabel}
      </button>

      {open && (
        <div
          className={`absolute ${align === 'left' ? 'left-0' : 'right-0'} top-full mt-1 z-50 w-72 sm:w-80 max-w-[90vw] bg-white border border-slate-200 rounded-xl shadow-xl p-2.5`}
        >
          <div className="flex flex-wrap items-center gap-1 border-b border-slate-100 pb-1.5 mb-2">
            {EMOJI_CATEGORIES.map((c) => (
              <button
                key={c.id}
                type="button"
                onClick={() => setCatId(c.id)}
                className={`px-2 py-1 rounded-md text-[11px] whitespace-nowrap font-medium ${
                  catId === c.id ? 'bg-slate-900 text-white' : 'text-slate-600 hover:bg-slate-100'
                }`}
              >
                {c.label}
              </button>
            ))}
          </div>
          <div className="grid grid-cols-8 gap-1 max-h-44 overflow-y-auto">
            {activeCat.emojis.map((em) => (
              <button
                key={em}
                type="button"
                onClick={() => onSelect(em)}
                className="h-8 w-8 flex items-center justify-center rounded hover:bg-slate-100 text-lg transition-transform hover:scale-110"
                title={em}
              >
                {em}
              </button>
            ))}
          </div>
          <div className="flex justify-end pt-1.5 mt-1.5 border-t border-slate-100">
            <button
              type="button"
              onClick={() => setOpen(false)}
              className="text-[11px] text-slate-500 hover:text-slate-800 px-2 py-0.5"
            >
              Close
            </button>
          </div>
        </div>
      )}
    </div>
  );
}
