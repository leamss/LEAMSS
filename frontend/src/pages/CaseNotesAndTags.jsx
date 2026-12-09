import { useState, useEffect } from 'react';
import { toast } from 'sonner';
import { Card, CardContent, CardHeader, CardTitle } from '@/components/ui/card';
import { Button } from '@/components/ui/button';
import { Badge } from '@/components/ui/badge';
import {
  StickyNote,
  Plus,
  Trash2,
  Pin,
  Tag,
  Loader2,
  X,
  MessageSquare,
  Mail,
  PhoneCall,
  FileText,
  Clock,
  Save,
  Pencil,
} from 'lucide-react';

const API =
  process.env.REACT_APP_BACKEND_URL ||
  (typeof window !== 'undefined' && window.location.hostname.includes('leamss.com')
    ? 'https://api.leamss.com'
    : 'http://localhost:8001');

const REMARK_TYPES = [
  {
    key: 'Dropped a Message',
    label: 'Dropped a Message',
    icon: MessageSquare,
    pillColor: 'border-emerald-300 bg-emerald-50 text-emerald-800',
    badgeColor: 'bg-emerald-50 text-emerald-800 border-emerald-200',
    placeholder: 'e.g., Dropped WhatsApp/portal message regarding pending documents...',
  },
  {
    key: 'Dropped a Mail',
    label: 'Dropped a Mail',
    icon: Mail,
    pillColor: 'border-indigo-300 bg-indigo-50 text-indigo-800',
    badgeColor: 'bg-indigo-50 text-indigo-800 border-indigo-200',
    placeholder: 'e.g., Sent email with checklist summary and submission timeline...',
  },
  {
    key: 'Called the Client',
    label: 'Called the Client',
    icon: PhoneCall,
    pillColor: 'border-blue-300 bg-blue-50 text-blue-800',
    badgeColor: 'bg-blue-50 text-blue-800 border-blue-200',
    placeholder: 'e.g., Called client to clarify work experience / passport details...',
  },
  {
    key: 'Other Remarks',
    label: 'Other Remarks',
    icon: FileText,
    pillColor: 'border-amber-300 bg-amber-50 text-amber-800',
    badgeColor: 'bg-amber-50 text-amber-800 border-amber-200',
    placeholder: 'e.g., Case assessment remarks, compliance updates, or internal notes...',
  },
];

function RemarkTypeSelector({ value, onChange }) {
  return (
    <div className="flex flex-wrap items-center gap-1.5">
      {REMARK_TYPES.map((t) => {
        const IconComp = t.icon;
        const isSelected = value === t.key;
        return (
          <button
            key={t.key}
            type="button"
            onClick={() => onChange(t.key)}
            className={`px-2.5 py-1 rounded-md text-xs font-semibold flex items-center gap-1.5 border transition-all ${
              isSelected
                ? `${t.pillColor} shadow-xs ring-1 ring-offset-1 ring-slate-400 font-bold`
                : 'bg-white text-slate-600 border-slate-200 hover:bg-slate-50'
            }`}
          >
            <IconComp className="w-3.5 h-3.5" />
            <span>{t.label}</span>
          </button>
        );
      })}
    </div>
  );
}

export default function CaseNotesAndTags({
  caseId,
  token,
  currentUser = null,
  openComposerSignal = 0,
  onNotesChange = null,
}) {
  const [notes, setNotes] = useState([]);
  const [tags, setTags] = useState([]);
  const [showForm, setShowForm] = useState(false);
  const [form, setForm] = useState({
    content: '',
    is_pinned: false,
    note_type: 'Other Remarks',
  });
  const [editingId, setEditingId] = useState(null);
  const [editForm, setEditForm] = useState({
    content: '',
    is_pinned: false,
    note_type: 'Other Remarks',
  });
  const [tagInput, setTagInput] = useState('');
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [savingEdit, setSavingEdit] = useState(false);

  const authToken = token || (typeof window !== 'undefined' ? localStorage.getItem('token') : '');

  useEffect(() => {
    if (openComposerSignal > 0) {
      setShowForm(true);
    }
  }, [openComposerSignal]);

  useEffect(() => {
    if (caseId) {
      setLoading(true);
      setEditingId(null);
      fetchNotes();
      fetchTags();
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [caseId]);

  const fetchNotes = async () => {
    try {
      const res = await fetch(`${API}/api/case-notes/case/${caseId}`, {
        headers: { Authorization: `Bearer ${authToken}` },
      });
      if (!res.ok) {
        setNotes([]);
        return;
      }
      const data = await res.json();
      const list = Array.isArray(data) ? data : [];
      setNotes(list);
    } catch (e) {
      console.error(e);
      setNotes([]);
    } finally {
      setLoading(false);
    }
  };

  const fetchTags = async () => {
    try {
      const res = await fetch(`${API}/api/case-notes/tags/${caseId}`, {
        headers: { Authorization: `Bearer ${authToken}` },
      });
      if (!res.ok) return;
      const data = await res.json();
      setTags(Array.isArray(data?.tags) ? data.tags : []);
    } catch (e) {
      console.error(e);
    }
  };

  const addNote = async () => {
    if (!form.content.trim() || saving) return;
    setSaving(true);
    try {
      const res = await fetch(`${API}/api/case-notes`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${authToken}`,
        },
        body: JSON.stringify({
          case_id: caseId,
          content: form.content.trim(),
          is_pinned: form.is_pinned,
          note_type: form.note_type,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        toast.error(data?.detail || 'Failed to save remark');
        return;
      }
      const updated = [data, ...notes];
      setNotes(updated);
      setForm({ content: '', is_pinned: false, note_type: 'Other Remarks' });
      setShowForm(false);
      toast.success('Case remark added');
      if (typeof onNotesChange === 'function') {
        onNotesChange(updated);
      }
    } catch (e) {
      console.error(e);
      toast.error('Network error while saving remark');
    } finally {
      setSaving(false);
    }
  };

  const startEditNote = (note) => {
    setEditingId(note.id);
    setEditForm({
      content: note.content || '',
      is_pinned: Boolean(note.is_pinned),
      note_type: note.note_type || 'Other Remarks',
    });
  };

  const updateNote = async (noteId) => {
    if (!editForm.content.trim() || savingEdit) return;
    setSavingEdit(true);
    try {
      const res = await fetch(`${API}/api/case-notes/${noteId}`, {
        method: 'PUT',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${authToken}`,
        },
        body: JSON.stringify({
          case_id: caseId,
          content: editForm.content.trim(),
          is_pinned: editForm.is_pinned,
          note_type: editForm.note_type,
        }),
      });
      const data = await res.json().catch(() => ({}));
      if (!res.ok) {
        toast.error(data?.detail || 'Failed to update remark');
        return;
      }
      const updated = notes.map((n) =>
        n.id === noteId
          ? {
              ...n,
              ...data,
              content: data.content || editForm.content.trim(),
              note_type: data.note_type || editForm.note_type,
              is_pinned: data.is_pinned !== undefined ? data.is_pinned : editForm.is_pinned,
              edited: true,
            }
          : n
      );
      setNotes(updated);
      setEditingId(null);
      toast.success('Remark updated');
      if (typeof onNotesChange === 'function') {
        onNotesChange(updated);
      }
    } catch (e) {
      console.error(e);
      toast.error('Network error while updating remark');
    } finally {
      setSavingEdit(false);
    }
  };

  const deleteNote = async (id) => {
    try {
      const res = await fetch(`${API}/api/case-notes/${id}`, {
        method: 'DELETE',
        headers: { Authorization: `Bearer ${authToken}` },
      });
      if (!res.ok) {
        const data = await res.json().catch(() => ({}));
        toast.error(data?.detail || 'Failed to delete remark');
        return;
      }
      const updated = notes.filter((n) => n.id !== id);
      setNotes(updated);
      if (editingId === id) setEditingId(null);
      toast.success('Remark deleted');
      if (typeof onNotesChange === 'function') {
        onNotesChange(updated);
      }
    } catch (e) {
      console.error(e);
      toast.error('Failed to delete remark');
    }
  };

  const addTag = async () => {
    if (!tagInput.trim()) return;
    const newTags = [...tags, tagInput.trim()];
    try {
      const res = await fetch(`${API}/api/case-notes/tags`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${authToken}`,
        },
        body: JSON.stringify({ case_id: caseId, tags: newTags }),
      });
      if (!res.ok) {
        toast.error('Failed to add tag');
        return;
      }
      setTags(newTags);
      setTagInput('');
    } catch (e) {
      console.error(e);
      toast.error('Failed to add tag');
    }
  };

  const removeTag = async (tag) => {
    const newTags = tags.filter((t) => t !== tag);
    try {
      const res = await fetch(`${API}/api/case-notes/tags`, {
        method: 'POST',
        headers: {
          'Content-Type': 'application/json',
          Authorization: `Bearer ${authToken}`,
        },
        body: JSON.stringify({ case_id: caseId, tags: newTags }),
      });
      if (!res.ok) {
        toast.error('Failed to remove tag');
        return;
      }
      setTags(newTags);
    } catch (e) {
      console.error(e);
      toast.error('Failed to remove tag');
    }
  };

  if (loading) {
    return (
      <div className="flex justify-center py-8">
        <Loader2 className="w-6 h-6 animate-spin" />
      </div>
    );
  }

  const remarkMeta = (typeStr) => {
    const norm = (typeStr || 'Other Remarks').toLowerCase();
    if (norm.includes('message')) return REMARK_TYPES[0];
    if (norm.includes('mail') || norm.includes('email')) return REMARK_TYPES[1];
    if (norm.includes('call')) return REMARK_TYPES[2];
    return REMARK_TYPES[3];
  };

  const activeTypeObj = remarkMeta(form.note_type);
  const sortedNotes = [...notes].sort((a, b) => {
    const pinDiff = (b.is_pinned ? 1 : 0) - (a.is_pinned ? 1 : 0);
    if (pinDiff !== 0) return pinDiff;
    return String(b.created_at || '').localeCompare(String(a.created_at || ''));
  });

  return (
    <div className="space-y-6" data-testid="case-notes-tags">
      {/* Tags Section */}
      <Card>
        <CardHeader className="pb-2">
          <CardTitle className="text-sm flex items-center gap-2">
            <Tag className="w-4 h-4" /> Case Tags
          </CardTitle>
        </CardHeader>
        <CardContent>
          <div className="flex flex-wrap gap-2 mb-2">
            {tags.map((tag) => (
              <Badge key={tag} variant="outline" className="gap-1 pr-1">
                {tag}
                <button
                  type="button"
                  onClick={() => removeTag(tag)}
                  className="ml-1 hover:text-red-500"
                >
                  <X className="w-3 h-3" />
                </button>
              </Badge>
            ))}
          </div>
          <div className="flex gap-2">
            <input
              className="border rounded-md px-2 py-1 text-sm flex-1"
              placeholder="Add tag..."
              value={tagInput}
              onChange={(e) => setTagInput(e.target.value)}
              onKeyDown={(e) => e.key === 'Enter' && addTag()}
              data-testid="tag-input"
            />
            <Button type="button" size="sm" onClick={addTag} data-testid="add-tag-btn">
              <Plus className="w-3 h-3" />
            </Button>
          </div>
        </CardContent>
      </Card>

      {/* Case Remarks Section */}
      <Card className="p-6">
        <div className="flex items-center justify-between flex-wrap gap-2 mb-4">
          <div className="flex items-center gap-2">
            <StickyNote className="w-4 h-4 text-[#2a777a]" />
            <h3 className="font-semibold text-base text-gray-900">
              Case Remarks ({notes.length})
            </h3>
            {notes.length > 0 && (
              <span className="text-xs text-slate-400">
                Chronological · Preserved without overwriting
              </span>
            )}
          </div>
          <Button
            type="button"
            size="sm"
            onClick={() => setShowForm(!showForm)}
            className="bg-[#2a777a] hover:bg-[#236466] text-white"
            data-testid="add-note-btn"
          >
            <Plus className="w-3.5 h-3.5 mr-1" /> Add Remark
          </Button>
        </div>

        {showForm && (
          <Card className="border-dashed border-slate-300 bg-slate-50/60 mb-4">
            <CardContent className="pt-4 space-y-3">
              <div>
                <label className="text-[11px] font-semibold text-slate-600 uppercase tracking-wider block mb-1.5">
                  Select Remark Type:
                </label>
                <RemarkTypeSelector
                  value={form.note_type}
                  onChange={(val) => setForm({ ...form, note_type: val })}
                />
              </div>

              <textarea
                className="w-full border border-slate-200 bg-white rounded-md p-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-[#2a777a]/30"
                rows={3}
                placeholder={activeTypeObj.placeholder}
                value={form.content}
                onChange={(e) => setForm({ ...form, content: e.target.value })}
                data-testid="note-content"
              />

              <div className="flex items-center flex-wrap gap-3">
                <label className="flex items-center gap-1 text-xs text-slate-600 cursor-pointer">
                  <input
                    type="checkbox"
                    checked={form.is_pinned}
                    onChange={(e) => setForm({ ...form, is_pinned: e.target.checked })}
                  />
                  <Pin className="w-3 h-3" /> Pin
                </label>
                {currentUser?.name && (
                  <span className="text-[11px] text-slate-500">
                    Logging as <strong className="text-slate-700">{currentUser.name}</strong>
                  </span>
                )}
                <div className="flex-1" />
                <Button
                  type="button"
                  size="sm"
                  onClick={addNote}
                  disabled={saving || !form.content.trim()}
                  className="bg-[#2a777a] hover:bg-[#236466] text-white gap-1.5"
                  data-testid="save-note-btn"
                >
                  {saving ? (
                    <>
                      <Loader2 className="w-3.5 h-3.5 animate-spin" />
                      <span>Saving...</span>
                    </>
                  ) : (
                    <>
                      <Save className="w-3.5 h-3.5" />
                      <span>Save Remark</span>
                    </>
                  )}
                </Button>
                <Button
                  type="button"
                  size="sm"
                  variant="outline"
                  onClick={() => setShowForm(false)}
                >
                  Cancel
                </Button>
              </div>
            </CardContent>
          </Card>
        )}

        {sortedNotes.length === 0 ? (
          <div className="p-6 bg-slate-50/70 border border-dashed border-slate-200 rounded-lg text-center text-slate-500 text-xs">
            <StickyNote className="w-5 h-5 text-slate-300 mx-auto mb-1.5" />
            <p className="font-semibold text-slate-700">No Remarks Recorded Yet</p>
            <p className="text-[11px] text-slate-400 mt-0.5">
              Click &ldquo;Add Remark&rdquo; to log calls, messages, emails, or case remarks.
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {sortedNotes.map((n) => {
              const meta = remarkMeta(n.note_type);
              const IconType = meta.icon;
              const isEditing = editingId === n.id;
              const dateDisplay =
                n.date_display ||
                (n.created_at
                  ? new Date(n.created_at).toLocaleDateString('en-US', {
                      month: 'short',
                      day: '2-digit',
                      year: 'numeric',
                    })
                  : '');
              const timeDisplay =
                n.time_display ||
                (n.created_at
                  ? new Date(n.created_at).toLocaleTimeString('en-US', {
                      hour: '2-digit',
                      minute: '2-digit',
                      hour12: true,
                    })
                  : '');

              return (
                <Card key={n.id} className="bg-slate-50/70 border border-slate-200 hover:border-slate-300 transition-colors">
                  <CardContent className="pt-3 pb-2.5 space-y-2">
                    {isEditing ? (
                      <div className="space-y-2.5">
                        <RemarkTypeSelector
                          value={editForm.note_type}
                          onChange={(val) => setEditForm({ ...editForm, note_type: val })}
                        />
                        <textarea
                          className="w-full border border-slate-200 bg-white rounded-md p-2 text-sm focus:outline-none focus:ring-2 focus:ring-[#2a777a]/30"
                          rows={3}
                          value={editForm.content}
                          onChange={(e) => setEditForm({ ...editForm, content: e.target.value })}
                          data-testid={`edit-note-content-${n.id}`}
                        />
                        <div className="flex items-center flex-wrap gap-2">
                          <label className="flex items-center gap-1 text-xs text-slate-600 cursor-pointer">
                            <input
                              type="checkbox"
                              checked={editForm.is_pinned}
                              onChange={(e) => setEditForm({ ...editForm, is_pinned: e.target.checked })}
                            />
                            <Pin className="w-3 h-3" /> Pin
                          </label>
                          <div className="flex-1" />
                          <Button
                            type="button"
                            size="sm"
                            onClick={() => updateNote(n.id)}
                            disabled={savingEdit || !editForm.content.trim()}
                            className="bg-[#2a777a] hover:bg-[#236466] text-white h-7 text-xs gap-1"
                            data-testid={`update-note-btn-${n.id}`}
                          >
                            {savingEdit ? (
                              <>
                                <Loader2 className="w-3 h-3 animate-spin" />
                                <span>Saving...</span>
                              </>
                            ) : (
                              <>
                                <Save className="w-3 h-3" />
                                <span>Save Changes</span>
                              </>
                            )}
                          </Button>
                          <Button
                            type="button"
                            size="sm"
                            variant="outline"
                            onClick={() => setEditingId(null)}
                            className="h-7 text-xs"
                          >
                            Cancel
                          </Button>
                        </div>
                      </div>
                    ) : (
                      <>
                        <div className="flex items-start justify-between gap-2">
                          <div className="flex items-center gap-1.5 flex-wrap">
                            <span
                              className={`inline-flex items-center gap-1 px-2 py-0.5 rounded text-[10px] font-bold border ${meta.badgeColor}`}
                            >
                              <IconType className="w-3 h-3" />
                              <span>{n.note_type || 'Other Remarks'}</span>
                            </span>
                            {n.is_pinned && (
                              <span className="inline-flex items-center gap-0.5 text-[10px] font-semibold text-amber-700 bg-amber-100/70 px-1.5 py-0.5 rounded">
                                <Pin className="w-2.5 h-2.5" /> Pinned
                              </span>
                            )}
                            {n.edited && (
                              <span className="text-[10px] text-slate-400 italic">(edited)</span>
                            )}
                          </div>
                          <div className="flex items-center gap-1.5 shrink-0">
                            <button
                              type="button"
                              onClick={() => startEditNote(n)}
                              className="text-slate-400 hover:text-[#2a777a] p-0.5 rounded"
                              title="Edit remark"
                              data-testid={`edit-note-btn-${n.id}`}
                            >
                              <Pencil className="w-3.5 h-3.5" />
                            </button>
                            <button
                              type="button"
                              onClick={() => deleteNote(n.id)}
                              className="text-slate-400 hover:text-red-500 p-0.5 rounded"
                              title="Delete remark"
                              data-testid={`delete-note-btn-${n.id}`}
                            >
                              <Trash2 className="w-3.5 h-3.5" />
                            </button>
                          </div>
                        </div>

                        <p className="text-sm text-slate-800 whitespace-pre-wrap leading-relaxed">
                          {n.content}
                        </p>

                        <div className="flex items-center justify-between flex-wrap gap-1 pt-1.5 border-t border-slate-200/70 text-[11px] text-slate-500">
                          <span className="font-medium text-slate-700">
                            {n.author_name || 'Case Manager'}
                            {n.author_role ? (
                              <span className="text-slate-400 font-normal"> · {n.author_role}</span>
                            ) : null}
                          </span>
                          <span className="font-mono text-[10px] text-slate-500 flex items-center gap-1">
                            <Clock className="w-3 h-3 text-slate-400" />
                            {dateDisplay}
                            {timeDisplay ? ` • ${timeDisplay}` : ''}
                          </span>
                        </div>
                      </>
                    )}
                  </CardContent>
                </Card>
              );
            })}
          </div>
        )}
      </Card>
    </div>
  );
}
