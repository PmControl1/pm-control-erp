import { useEffect, useState } from 'react';
import { useTranslation } from 'react-i18next';
import clsx from 'clsx';

import type { MoneyCandidate, MoneyField, MoneyState, TextField } from '../api';
import { formatAmount, normaliseAmountInput } from '../data/format';
import { fieldLabel, sourceLabel } from './labels';

const inputCls =
  'h-9 w-full rounded-md border bg-surface-primary px-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-oe-blue/30 disabled:bg-surface-secondary disabled:text-content-secondary';

function SourceChip({ source, onShow }: { source?: { kind: string; page_id?: string }; onShow: (pageId: string) => void }) {
  const { t } = useTranslation();
  const label = sourceLabel(t, source?.kind);
  if (source?.page_id) {
    return (
      <button
        type="button"
        onClick={() => onShow(source.page_id!)}
        className="rounded bg-oe-blue/10 px-1.5 py-0.5 text-[11px] text-oe-blue hover:bg-oe-blue/20"
        title={t('iskania.field.show_source', { defaultValue: 'Show the page this was read from' })}
      >
        {label} · {source.page_id}
      </button>
    );
  }
  return <span className="rounded bg-surface-secondary px-1.5 py-0.5 text-[11px] text-content-tertiary">{label}</span>;
}

export function MoneyRow({
  name,
  field,
  disabled,
  flagged,
  onSave,
  onShow,
}: {
  name: string;
  field: MoneyField | undefined;
  disabled: boolean;
  flagged: boolean;
  onSave: (edit: { value?: string; state?: MoneyState }) => void;
  onShow: (pageId: string) => void;
}) {
  const { t } = useTranslation();
  const display = field?.state === 'known' ? formatAmount(field.value) : '';
  const [text, setText] = useState(display);
  const [invalid, setInvalid] = useState(false);
  useEffect(() => {
    setText(display);
    setInvalid(false);
  }, [display]);

  const commit = () => {
    if (text.trim() === display.trim()) return;
    if (!text.trim()) return;
    const value = normaliseAmountInput(text);
    if (value === null) {
      setInvalid(true);
      return;
    }
    onSave({ value });
  };
  const a = field?.candidates?.a;
  const b = field?.candidates?.b;
  const conflict = field?.source?.kind === 'conflict';

  return (
    <div id={`iskania-field-${name}`} className={clsx('rounded-md p-2', flagged && 'bg-amber-50 ring-1 ring-amber-300 dark:bg-amber-950/30')}>
      <div className="mb-1 flex items-center justify-between gap-2">
        <label className="text-xs font-medium text-content-secondary" htmlFor={`iskania-input-${name}`}>
          {fieldLabel(t, name)}
        </label>
        <SourceChip source={field?.source} onShow={onShow} />
      </div>
      <div className="flex gap-1.5">
        <input
          id={`iskania-input-${name}`}
          className={clsx(inputCls, 'text-right tabular-nums', invalid ? 'border-red-500' : 'border-border')}
          value={field?.state === 'absent' ? '' : text}
          placeholder={field?.state === 'absent' ? t('iskania.money.absent', { defaultValue: 'none' }) : field?.state === 'unknown' ? t('iskania.money.unknown', { defaultValue: 'not read' }) : ''}
          disabled={disabled}
          inputMode="decimal"
          onChange={(e) => {
            setText(e.target.value);
            setInvalid(false);
          }}
          onBlur={commit}
          onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
        />
        <select
          className={clsx(inputCls, 'w-28 border-border')}
          value={field?.state ?? 'unknown'}
          disabled={disabled}
          aria-label={t('iskania.money.state', { defaultValue: 'Is there such an amount?' })}
          onChange={(e) => {
            const state = e.target.value as MoneyState;
            if (state === 'known') {
              const value = normaliseAmountInput(text);
              if (value !== null) onSave({ value });
              return;
            }
            onSave({ state });
          }}
        >
          <option value="known">{t('iskania.money.known', { defaultValue: 'amount' })}</option>
          <option value="absent">{t('iskania.money.absent', { defaultValue: 'none' })}</option>
          <option value="unknown">{t('iskania.money.unknown', { defaultValue: 'not read' })}</option>
        </select>
      </div>
      {(conflict || (a && b && a.value !== b.value)) && !disabled && (
        <div className="mt-1 flex flex-wrap items-center gap-1.5 text-[11px] text-content-secondary">
          {(
            [
              ['A', a],
              ['B', b],
            ] as [string, MoneyCandidate | null | undefined][]
          ).map(([tag, c]) =>
            c && c.state === 'known' ? (
              <button
                key={tag}
                type="button"
                className="rounded border border-border px-1.5 py-0.5 hover:border-oe-blue"
                onClick={() => onSave({ value: c.value! })}
                title={t('iskania.money.use_candidate', { defaultValue: 'Use this value' })}
              >
                {tag}: {formatAmount(c.value)}
                {c.page_id ? ` (${c.page_id})` : ''}
              </button>
            ) : null,
          )}
        </div>
      )}
    </div>
  );
}

export function TextRow({
  name,
  field,
  disabled,
  flagged,
  options,
  type = 'text',
  onSave,
  onShow,
}: {
  name: string;
  field: TextField | undefined;
  disabled: boolean;
  flagged: boolean;
  options?: { value: string; label: string }[];
  type?: 'text' | 'date';
  onSave: (value: string) => void;
  onShow: (pageId: string) => void;
}) {
  const { t } = useTranslation();
  const current = field?.value ?? '';
  const [text, setText] = useState(current);
  useEffect(() => setText(current), [current]);
  const commit = (value: string) => {
    if (value.trim() !== current.trim()) onSave(value.trim());
  };
  return (
    <div id={`iskania-field-${name}`} className={clsx('rounded-md p-2', flagged && 'bg-amber-50 ring-1 ring-amber-300 dark:bg-amber-950/30')}>
      <div className="mb-1 flex items-center justify-between gap-2">
        <label className="text-xs font-medium text-content-secondary" htmlFor={`iskania-input-${name}`}>
          {fieldLabel(t, name)}
        </label>
        <SourceChip source={field?.source} onShow={onShow} />
      </div>
      {options ? (
        <select
          id={`iskania-input-${name}`}
          className={clsx(inputCls, 'border-border')}
          value={current}
          disabled={disabled}
          onChange={(e) => commit(e.target.value)}
        >
          <option value="">{t('iskania.choose', { defaultValue: 'Choose…' })}</option>
          {current && !options.some((o) => o.value === current) && <option value={current}>{current}</option>}
          {options.map((o) => (
            <option key={o.value} value={o.value}>
              {o.label}
            </option>
          ))}
        </select>
      ) : (
        <input
          id={`iskania-input-${name}`}
          type={type}
          className={clsx(inputCls, 'border-border')}
          value={text}
          disabled={disabled}
          onChange={(e) => setText(e.target.value)}
          onBlur={() => commit(text)}
          onKeyDown={(e) => e.key === 'Enter' && (e.target as HTMLInputElement).blur()}
        />
      )}
    </div>
  );
}

export function TotalRow({ name, value, currency, big }: { name: string; value: string | null | undefined; currency: string; big?: boolean }) {
  const { t } = useTranslation();
  return (
    <div className={clsx('flex items-baseline justify-between gap-3', big ? 'border-t border-border pt-2' : '')}>
      <span className={clsx(big ? 'text-sm font-semibold text-content-primary' : 'text-xs text-content-secondary')}>{fieldLabel(t, name)}</span>
      <span className={clsx('tabular-nums', big ? 'text-2xl font-bold text-content-primary' : 'text-sm text-content-primary')}>
        {formatAmount(value)} {currency}
      </span>
    </div>
  );
}
