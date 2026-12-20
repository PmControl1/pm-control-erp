/**
 * Project settings (administrators only): configure a project once, check a
 * sample cover and register copy, then enable it for engineers.
 *
 * Every save is a new version on the server and has to be checked again.
 */

import { useEffect, useMemo, useState } from 'react';
import { useTranslation } from 'react-i18next';
import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { CheckCircle2, Download, Plug, Upload } from 'lucide-react';

import { Badge, Button, Card } from '@/shared/ui';
import { fetchProjectList } from '@/shared/lib/projectList';
import { fmtList } from '@/shared/lib/formatters';
import { useToastStore } from '@/stores/useToastStore';

import { iskaniaApi, iskaniaUrls, type Profile, type ProfileConfig, type Status } from './api';
import { download, openPdf } from './components/files';
import { readinessLabel, registerFieldLabel } from './components/labels';

const inputCls =
  'h-9 w-full rounded-md border border-border bg-surface-primary px-2.5 text-sm focus:outline-none focus:ring-2 focus:ring-oe-blue/30';

const REGISTER_FIELDS = [
  'request_number',
  'invoice_date',
  'invoice_number',
  'client',
  'subproject',
  'requester',
  'supplier',
  'supplier_eik',
  'description',
  'budget_article',
  'payment_type',
  'act_numbers',
  'work_amount',
  'advance',
  'guarantee',
  'bonus_penalty',
  'tax_base',
  'vat_amount',
  'invoice_gross',
  'payable',
] as const;

function emptyConfig(name: string): ProfileConfig {
  return {
    display_name: name,
    clients: [],
    subprojects: [],
    manager: '',
    requesters: [],
    default_requester: '',
    approvers: [],
    budget_codes: [],
    supplier_contracts: [],
    payment_types: [],
    money: { currency: 'EUR', vat_rate: '20', rounding_places: 2, tolerance: '0.01' },
    documents: { cover_template: 'standard_v1', title: 'ИСКАНЕ ЗА ПЛАЩАНЕ', attachment_order: ['invoice', 'invoice_continuation', 'protocol', 'handwritten_version', 'settlement_22', 'supporting'], output_name: '{number} {supplier} {invoice}' },
    register: { worksheet: '', header_row: 0, header_fingerprint: {}, first_row: 2, last_row: 1000, columns: {}, formula_columns: [], signs: {}, work_amount_multiplier: '1', mapping_verified: false, live_approved: false, publish_path: '' },
    numbering: { mode: 'test', series: '', prefix: '', test_prefix: 'ТЕСТ-', start_at: 1, width: 0 },
  };
}

export function SettingsTab({ status }: { status: Status }) {
  const { t } = useTranslation();
  const allProjects = useQuery({ queryKey: ['projects'], queryFn: () => fetchProjectList<{ id: string; name: string }[]>() });
  const profiles = useQuery({ queryKey: ['iskania', 'projects'], queryFn: iskaniaApi.projects });
  const [projectId, setProjectId] = useState('');
  const byId = useMemo(() => new Map((profiles.data?.items ?? []).map((p) => [p.project_id, p])), [profiles.data]);

  return (
    <div className="space-y-4">
      <ApiPanel status={status} />
      <Card className="space-y-2 p-4">
        <label className="text-sm font-medium text-content-primary" htmlFor="iskania-settings-project">
          {t('iskania.settings.project', { defaultValue: 'Project to configure' })}
        </label>
        <select id="iskania-settings-project" className={inputCls} value={projectId} onChange={(e) => setProjectId(e.target.value)}>
          <option value="">{t('iskania.upload.choose_project', { defaultValue: 'Choose a project' })}</option>
          {(allProjects.data ?? []).map((p) => {
            const prof = byId.get(p.id);
            const state = prof?.usable
              ? t('iskania.settings.state_enabled', { defaultValue: 'enabled' })
              : prof
                ? t('iskania.settings.state_configured', { defaultValue: 'configured, not enabled' })
                : '';
            return (
              <option key={p.id} value={p.id}>
                {p.name}
                {state ? ` (${state})` : ''}
              </option>
            );
          })}
        </select>
      </Card>
      {projectId && <ProfileEditor key={projectId} projectId={projectId} projectName={(allProjects.data ?? []).find((p) => p.id === projectId)?.name ?? ''} />}
    </div>
  );
}

function ApiPanel({ status }: { status: Status }) {
  const { t } = useTranslation();
  const { addToast } = useToastStore();
  const test = useMutation({
    mutationFn: iskaniaApi.selfTest,
    onSuccess: (r) =>
      addToast({
        type: r.ok ? 'success' : 'error',
        title: r.ok
          ? t('iskania.settings.self_test_ok', { defaultValue: 'The model read the synthetic page ({{ms}} ms)', ms: r.duration_ms })
          : t('iskania.settings.self_test_failed', { defaultValue: 'The connection test failed' }),
        message: r.ok ? r.model : r.message,
      }),
    onError: (e: unknown) => addToast({ type: 'error', title: t('iskania.settings.self_test_failed', { defaultValue: 'The connection test failed' }), message: e instanceof Error ? e.message : String(e) }),
  });
  const row = (label: string, ok: boolean, value?: string) => (
    <div className="flex items-center gap-2 text-sm">
      <span className={ok ? 'text-green-600' : 'text-content-tertiary'}>{ok ? '●' : '○'}</span>
      <span className="text-content-secondary">{label}</span>
      {value && <span className="font-mono text-xs text-content-primary">{value}</span>}
    </div>
  );
  return (
    <Card className="flex flex-wrap items-start justify-between gap-3 p-4">
      <div className="space-y-1">
        <div className="mb-1 flex items-center gap-2 text-sm font-semibold text-content-primary">
          <Plug size={15} /> {t('iskania.settings.api', { defaultValue: 'Reading service' })}
        </div>
        {row(t('iskania.settings.module_on', { defaultValue: 'Module switched on' }), status.enabled)}
        {row(t('iskania.settings.key', { defaultValue: 'Server API key configured' }), status.key_configured)}
        {row(t('iskania.settings.external', { defaultValue: 'Real documents may be sent for reading' }), status.external_processing)}
        {row(t('iskania.settings.model', { defaultValue: 'Model' }), true, status.model)}
        {row(t('iskania.settings.register_mode', { defaultValue: 'Register mode' }), true, status.register_mode)}
      </div>
      <Button variant="secondary" size="sm" disabled={!status.key_configured} loading={test.isPending} onClick={() => test.mutate()}>
        {t('iskania.settings.self_test', { defaultValue: 'Test with a synthetic page' })}
      </Button>
    </Card>
  );
}

function ProfileEditor({ projectId, projectName }: { projectId: string; projectName: string }) {
  const { t } = useTranslation();
  const queryClient = useQueryClient();
  const { addToast } = useToastStore();
  const profile = useQuery({ queryKey: ['iskania', 'profile', projectId], queryFn: () => iskaniaApi.profile(projectId) });
  const [config, setConfig] = useState<ProfileConfig>(emptyConfig(projectName));
  const [dirty, setDirty] = useState(false);
  const [verify, setVerify] = useState({ note: '', excel_checked: false, mapping_verified: false });

  useEffect(() => {
    if (profile.data && profile.data.version > 0) {
      setConfig(profile.data.config);
      setDirty(false);
    }
  }, [profile.data]);

  const done = (p: Profile) => {
    queryClient.setQueryData(['iskania', 'profile', projectId], p);
    queryClient.invalidateQueries({ queryKey: ['iskania', 'projects'] });
  };
  const onError = (e: unknown) => addToast({ type: 'error', title: t('iskania.action_failed', { defaultValue: 'That did not work' }), message: e instanceof Error ? e.message : String(e) });
  const save = useMutation({ mutationFn: () => iskaniaApi.saveProfile(projectId, config), onSuccess: (p) => { done(p); setDirty(false); addToast({ type: 'success', title: t('iskania.settings.saved', { defaultValue: 'Saved as version {{v}}', v: p.version }) }); }, onError });
  const uploadTemplate = useMutation({ mutationFn: (f: File) => iskaniaApi.uploadTemplate(projectId, f), onSuccess: done, onError });
  const uploadLogo = useMutation({ mutationFn: (f: File) => iskaniaApi.uploadLogo(projectId, f), onSuccess: done, onError });
  const sample = useMutation({ mutationFn: () => iskaniaApi.sample(projectId), onSuccess: () => profile.refetch(), onError });
  const verifyMut = useMutation({ mutationFn: () => iskaniaApi.verify(projectId, verify), onSuccess: done, onError });
  const enable = useMutation({ mutationFn: (on: boolean) => iskaniaApi.enable(projectId, on), onSuccess: done, onError });

  const p = profile.data;
  const update = (patch: Partial<ProfileConfig>) => {
    setConfig((c) => ({ ...c, ...patch }));
    setDirty(true);
  };
  const reg = config.register;
  const setReg = (patch: Partial<ProfileConfig['register']>) => update({ register: { ...reg, ...patch } });
  const report = p?.verification.report;

  return (
    <div className="space-y-4">
      {p && (
        <Card className="flex flex-wrap items-center gap-3 p-4">
          <span className="text-sm text-content-secondary">
            {t('iskania.settings.version', { defaultValue: 'Version {{v}}', v: p.version })}
          </span>
          <Badge variant={p.usable ? 'success' : 'neutral'}>
            {p.usable ? t('iskania.settings.state_enabled', { defaultValue: 'enabled' }) : t('iskania.settings.state_disabled', { defaultValue: 'not enabled' })}
          </Badge>
          {p.readiness.length > 0 && (
            <span className="text-xs text-content-secondary">
              {t('iskania.settings.missing', { defaultValue: 'Still needed:' })} {fmtList(p.readiness.map((r) => readinessLabel(t, r)))}
            </span>
          )}
          <span className="ml-auto" />
          {p.enabled ? (
            <Button size="sm" variant="secondary" loading={enable.isPending} onClick={() => enable.mutate(false)}>
              {t('iskania.settings.disable', { defaultValue: 'Disable for engineers' })}
            </Button>
          ) : (
            <Button size="sm" variant="primary" disabled={p.readiness.length > 0 || dirty} loading={enable.isPending} onClick={() => enable.mutate(true)}>
              {t('iskania.settings.enable', { defaultValue: 'Enable for engineers' })}
            </Button>
          )}
        </Card>
      )}

      <Card className="grid gap-3 p-4 md:grid-cols-2">
        <Heading>{t('iskania.settings.parties', { defaultValue: 'Project and parties' })}</Heading>
        <Field label={t('iskania.settings.display_name', { defaultValue: 'Name on the cover' })}>
          <input className={inputCls} value={config.display_name} onChange={(e) => update({ display_name: e.target.value })} />
        </Field>
        <Field label={t('iskania.settings.manager', { defaultValue: 'Project manager' })}>
          <input className={inputCls} value={config.manager} onChange={(e) => update({ manager: e.target.value })} />
        </Field>
        <Rows
          title={t('iskania.settings.clients', { defaultValue: 'Approved clients (legal name and ЕИК)' })}
          rows={config.clients}
          columns={[['name', t('iskania.settings.legal_name', { defaultValue: 'Legal name' })], ['eik', 'ЕИК']]}
          empty={{ name: '', eik: '' }}
          onChange={(clients) => update({ clients })}
        />
        <Field label={t('iskania.settings.subprojects', { defaultValue: 'Subprojects (one per line)' })}>
          <textarea className={`${inputCls} h-20 py-1.5`} value={config.subprojects.join('\n')} onChange={(e) => update({ subprojects: lines(e.target.value) })} />
        </Field>
        <Field label={t('iskania.settings.requesters', { defaultValue: 'Requesters (one per line)' })}>
          <textarea className={`${inputCls} h-20 py-1.5`} value={config.requesters.join('\n')} onChange={(e) => update({ requesters: lines(e.target.value) })} />
        </Field>
        <Field label={t('iskania.settings.default_requester', { defaultValue: 'Default requester' })}>
          <input className={inputCls} value={config.default_requester} onChange={(e) => update({ default_requester: e.target.value })} />
        </Field>
        <Rows
          title={t('iskania.settings.approvers', { defaultValue: 'Approval names and titles on the cover' })}
          rows={config.approvers}
          columns={[['role', t('iskania.settings.role', { defaultValue: 'Role (prepared / checked / approved)' })], ['name', t('iskania.settings.name', { defaultValue: 'Name' })], ['title', t('iskania.settings.title_col', { defaultValue: 'Title' })]]}
          empty={{ role: 'approved', name: '', title: '' }}
          onChange={(approvers) => update({ approvers: approvers as ProfileConfig['approvers'] })}
        />

        <Heading>{t('iskania.settings.budget', { defaultValue: 'Budget and contracts' })}</Heading>
        <Rows
          title={t('iskania.settings.budget_codes', { defaultValue: 'Budget articles' })}
          rows={config.budget_codes}
          columns={[['code', t('iskania.settings.code', { defaultValue: 'Code' })], ['activity', t('iskania.settings.activity', { defaultValue: 'Activity' })]]}
          empty={{ code: '', activity: '' }}
          onChange={(budget_codes) => update({ budget_codes })}
        />
        <Rows
          title={t('iskania.settings.payment_types', { defaultValue: 'Payment types (as the register writes them)' })}
          rows={config.payment_types.map((x) => ({ code: x.code, label: x.label }))}
          columns={[['code', t('iskania.settings.code', { defaultValue: 'Code' })], ['label', t('iskania.settings.label', { defaultValue: 'Label' })]]}
          empty={{ code: '', label: '' }}
          onChange={(rows) => update({ payment_types: rows.map((r) => ({ code: r.code, label: r.label, vat_exempt: false, verified: false })) })}
        />
        <Rows
          title={t('iskania.settings.contracts', { defaultValue: 'Supplier defaults (optional)' })}
          rows={config.supplier_contracts}
          columns={[['supplier_eik', 'ЕИК'], ['supplier_name', t('iskania.settings.name', { defaultValue: 'Name' })], ['contract', t('iskania.settings.contract', { defaultValue: 'Contract' })], ['budget_code', t('iskania.settings.code', { defaultValue: 'Code' })], ['payment_type', t('iskania.settings.payment_type', { defaultValue: 'Payment type' })]]}
          empty={{ supplier_eik: '', supplier_name: '', contract: '', budget_code: '', payment_type: '' }}
          onChange={(supplier_contracts) => update({ supplier_contracts })}
        />

        <Heading>{t('iskania.settings.documents', { defaultValue: 'Cover' })}</Heading>
        <Field label={t('iskania.settings.cover_title', { defaultValue: 'Cover title' })}>
          <input className={inputCls} value={config.documents.title} onChange={(e) => update({ documents: { ...config.documents, title: e.target.value } })} />
        </Field>
        <Field label={t('iskania.settings.logo', { defaultValue: 'Logo or project photo' })}>
          <FilePick accept="image/png,image/jpeg" label={p?.has_logo ? t('iskania.settings.replace', { defaultValue: 'Replace' }) : t('iskania.settings.upload', { defaultValue: 'Upload' })} loading={uploadLogo.isPending} onPick={(f) => uploadLogo.mutate(f)} />
        </Field>

        <Heading>{t('iskania.settings.register', { defaultValue: 'Register workbook' })}</Heading>
        <Field label={t('iskania.settings.template', { defaultValue: 'Workbook (a test copy of the register)' })}>
          <div className="flex items-center gap-2">
            <FilePick accept=".xlsx,.xlsm" label={p?.has_template ? t('iskania.settings.replace', { defaultValue: 'Replace' }) : t('iskania.settings.upload', { defaultValue: 'Upload' })} loading={uploadTemplate.isPending} onPick={(f) => uploadTemplate.mutate(f)} />
            <span className="truncate text-xs text-content-secondary">{p?.template_filename}</span>
          </div>
        </Field>
        <Field label={t('iskania.settings.worksheet', { defaultValue: 'Worksheet' })}>
          <input className={inputCls} value={reg.worksheet} onChange={(e) => setReg({ worksheet: e.target.value })} />
        </Field>
        <div className="grid grid-cols-3 gap-2">
          <Field label={t('iskania.settings.header_row', { defaultValue: 'Header row' })}>
            <input className={inputCls} type="number" min={0} value={reg.header_row} onChange={(e) => setReg({ header_row: Number(e.target.value) })} />
          </Field>
          <Field label={t('iskania.settings.first_row', { defaultValue: 'First row' })}>
            <input className={inputCls} type="number" min={1} value={reg.first_row} onChange={(e) => setReg({ first_row: Number(e.target.value) })} />
          </Field>
          <Field label={t('iskania.settings.last_row', { defaultValue: 'Last supported row' })}>
            <input className={inputCls} type="number" min={1} value={reg.last_row} onChange={(e) => setReg({ last_row: Number(e.target.value) })} />
          </Field>
        </div>
        <Field label={t('iskania.settings.fingerprint', { defaultValue: 'Header check (one per line, e.g. A=№)' })}>
          <textarea
            className={`${inputCls} h-24 py-1.5 font-mono text-xs`}
            value={Object.entries(reg.header_fingerprint).map(([k, v]) => `${k}=${v}`).join('\n')}
            onChange={(e) => setReg({ header_fingerprint: Object.fromEntries(lines(e.target.value).map((l) => [l.split('=')[0]!.trim().toUpperCase(), l.split('=').slice(1).join('=').trim()]).filter(([k]) => k)) })}
          />
        </Field>
        <Field label={t('iskania.settings.formula_columns', { defaultValue: 'Formula columns never written (e.g. J, M, Q)' })}>
          <input className={inputCls} value={reg.formula_columns.join(',')} onChange={(e) => setReg({ formula_columns: e.target.value.split(',').map((x) => x.trim().toUpperCase()).filter(Boolean) })} />
        </Field>
        <div className="md:col-span-2">
          <div className="mb-1 text-xs font-medium text-content-secondary">{t('iskania.settings.columns', { defaultValue: 'Which column each value goes to (leave empty when not written)' })}</div>
          <div className="grid grid-cols-2 gap-2 sm:grid-cols-4 lg:grid-cols-5">
            {REGISTER_FIELDS.map((f) => (
              <label key={f} className="text-xs text-content-secondary">
                <span className="block truncate" title={f}>{registerFieldLabel(t, f)}</span>
                <input className={`${inputCls} h-8 font-mono uppercase`} value={reg.columns[f] ?? ''} maxLength={3} onChange={(e) => setReg({ columns: cleanColumns({ ...reg.columns, [f]: e.target.value.toUpperCase() }) })} />
              </label>
            ))}
          </div>
        </div>
        <div className="grid grid-cols-3 gap-2 md:col-span-2">
          {(['advance', 'guarantee', 'bonus_penalty'] as const).map((k) => (
            <Field key={k} label={`${registerFieldLabel(t, k)}: ${t('iskania.settings.sign', { defaultValue: 'sign in the register' })}`}>
              <select className={inputCls} value={String(reg.signs[k] ?? 1)} onChange={(e) => setReg({ signs: { ...reg.signs, [k]: Number(e.target.value) } })}>
                <option value="1">+</option>
                <option value="-1">−</option>
              </select>
            </Field>
          ))}
        </div>
        <Field label={t('iskania.settings.multiplier', { defaultValue: 'Work amount multiplier (1 unless the column holds another currency)' })}>
          <input className={inputCls} value={reg.work_amount_multiplier} onChange={(e) => setReg({ work_amount_multiplier: e.target.value })} />
        </Field>

        <Heading>{t('iskania.settings.numbering', { defaultValue: 'Numbering' })}</Heading>
        <Field label={t('iskania.settings.numbering_mode', { defaultValue: 'Who gives the numbers' })}>
          <select className={inputCls} value={config.numbering.mode} onChange={(e) => update({ numbering: { ...config.numbering, mode: e.target.value as ProfileConfig['numbering']['mode'] } })}>
            <option value="test">{t('iskania.settings.numbering_test', { defaultValue: 'Test numbers (always in copy mode)' })}</option>
            <option value="erp">{t('iskania.settings.numbering_erp', { defaultValue: 'The ERP reserves the next number' })}</option>
            <option value="manual">{t('iskania.settings.numbering_manual', { defaultValue: 'A registrar enters the number' })}</option>
          </select>
        </Field>
        <div className="grid grid-cols-3 gap-2">
          <Field label={t('iskania.settings.series', { defaultValue: 'Series' })}>
            <input className={inputCls} value={config.numbering.series} onChange={(e) => update({ numbering: { ...config.numbering, series: e.target.value } })} />
          </Field>
          <Field label={t('iskania.settings.test_prefix', { defaultValue: 'Test prefix' })}>
            <input className={inputCls} value={config.numbering.test_prefix} onChange={(e) => update({ numbering: { ...config.numbering, test_prefix: e.target.value } })} />
          </Field>
          <Field label={t('iskania.settings.start_at', { defaultValue: 'Start at' })}>
            <input className={inputCls} type="number" min={1} value={config.numbering.start_at} onChange={(e) => update({ numbering: { ...config.numbering, start_at: Number(e.target.value) } })} />
          </Field>
        </div>

        <div className="flex items-center gap-3 md:col-span-2">
          <Button variant="primary" disabled={!dirty} loading={save.isPending} onClick={() => save.mutate()}>
            {t('iskania.settings.save', { defaultValue: 'Save as a new version' })}
          </Button>
          {dirty && <span className="text-xs text-content-secondary">{t('iskania.settings.unsaved', { defaultValue: 'Unsaved changes' })}</span>}
        </div>
      </Card>

      {p && p.version > 0 && (
        <Card className="space-y-3 p-4">
          <Heading>{t('iskania.settings.check', { defaultValue: 'Check a sample before enabling' })}</Heading>
          <div className="flex flex-wrap gap-2">
            <Button variant="secondary" size="sm" disabled={dirty} loading={sample.isPending} onClick={() => sample.mutate()}>
              {t('iskania.settings.make_sample', { defaultValue: 'Generate a sample cover and register copy' })}
            </Button>
            {p.verification.has_sample_cover && (
              <Button variant="ghost" size="sm" icon={<Download size={14} />} onClick={() => openPdf(iskaniaUrls.sample(projectId, 'cover')).catch(onError)}>
                {t('iskania.settings.sample_cover', { defaultValue: 'Sample cover' })}
              </Button>
            )}
            {p.verification.has_sample_workbook && (
              <Button variant="ghost" size="sm" icon={<Download size={14} />} onClick={() => download(iskaniaUrls.sample(projectId, 'workbook'), 'sample.xlsx').catch(onError)}>
                {t('iskania.settings.sample_workbook', { defaultValue: 'Sample register copy' })}
              </Button>
            )}
          </div>
          {report?.template && (
            <div className="rounded-md bg-surface-secondary p-3 text-xs">
              {report.template.ok ? (
                <span className="text-green-700 dark:text-green-400">
                  <CheckCircle2 size={13} className="mr-1 inline" />
                  {t('iskania.settings.template_ok', {
                    defaultValue: 'The workbook matches the layout. The sample was written to row {{row}} with a payable of {{payable}}. Open it in desktop Excel and compare.',
                    row: report.sample_row ?? '',
                    payable: report.sample_payable ?? '',
                  })}
                </span>
              ) : (
                <ul className="list-inside list-disc text-red-700 dark:text-red-400">
                  {(report.template.problems ?? []).map((pr, i) => (
                    <li key={i}>
                      {pr.code} {Object.entries(pr).filter(([k]) => k !== 'code').map(([k, v]) => `${k}=${v}`).join(' ')}
                    </li>
                  ))}
                </ul>
              )}
            </div>
          )}
          {p.verification.has_sample_cover && (
            <div className="space-y-2">
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={verify.excel_checked} onChange={(e) => setVerify({ ...verify, excel_checked: e.target.checked })} />
                {t('iskania.settings.excel_checked', { defaultValue: 'I opened the sample copy in desktop Excel; its totals match the sample payable' })}
              </label>
              <label className="flex items-center gap-2 text-sm">
                <input type="checkbox" checked={verify.mapping_verified} onChange={(e) => setVerify({ ...verify, mapping_verified: e.target.checked })} />
                {t('iskania.settings.mapping_verified', { defaultValue: 'The columns are mapped correctly for every payment type we use' })}
              </label>
              <input className={inputCls} placeholder={t('iskania.settings.verify_note', { defaultValue: 'Note (what was checked)' })} value={verify.note} onChange={(e) => setVerify({ ...verify, note: e.target.value })} />
              <Button variant="secondary" size="sm" loading={verifyMut.isPending} onClick={() => verifyMut.mutate()}>
                {t('iskania.settings.verify', { defaultValue: 'Record the check' })}
              </Button>
              {p.verified_at && (
                <div className="text-xs text-green-700 dark:text-green-400">
                  {t('iskania.settings.verified', { defaultValue: 'Checked for this version.' })}
                </div>
              )}
            </div>
          )}
        </Card>
      )}
    </div>
  );
}

function lines(text: string): string[] {
  return text.split('\n').map((l) => l.trim()).filter(Boolean);
}

function cleanColumns(cols: Record<string, string>): Record<string, string> {
  return Object.fromEntries(Object.entries(cols).filter(([, v]) => /^[A-Z]{1,3}$/.test(v)));
}

function Heading({ children }: { children: React.ReactNode }) {
  return <h3 className="pt-2 text-xs font-semibold uppercase tracking-wide text-content-tertiary md:col-span-2">{children}</h3>;
}

function Field({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <label className="block space-y-1">
      <span className="block text-xs font-medium text-content-secondary">{label}</span>
      {children}
    </label>
  );
}

function FilePick({ accept, label, loading, onPick }: { accept: string; label: string; loading?: boolean; onPick: (f: File) => void }) {
  return (
    <span className="inline-flex">
      <label className="inline-flex cursor-pointer items-center gap-1.5 rounded-md border border-border px-3 py-1.5 text-sm hover:bg-surface-secondary">
        <Upload size={14} />
        {loading ? '…' : label}
        <input
          type="file"
          accept={accept}
          hidden
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) onPick(f);
            e.target.value = '';
          }}
        />
      </label>
    </span>
  );
}

function Rows<T extends Record<string, string>>({
  title,
  rows,
  columns,
  empty,
  onChange,
}: {
  title: string;
  rows: T[];
  columns: [keyof T & string, string][];
  empty: T;
  onChange: (rows: T[]) => void;
}) {
  const { t } = useTranslation();
  return (
    <div className="space-y-1 md:col-span-2">
      <div className="text-xs font-medium text-content-secondary">{title}</div>
      {rows.map((row, i) => (
        <div key={i} className="flex gap-1.5">
          {columns.map(([key, label]) => (
            <input
              key={key}
              className={`${inputCls} h-8`}
              placeholder={label}
              value={row[key] ?? ''}
              onChange={(e) => onChange(rows.map((r, j) => (j === i ? { ...r, [key]: e.target.value } : r)))}
            />
          ))}
          <button type="button" className="px-2 text-content-tertiary hover:text-content-primary" onClick={() => onChange(rows.filter((_, j) => j !== i))} aria-label={t('iskania.upload.remove', { defaultValue: 'Remove' })}>
            ✕
          </button>
        </div>
      ))}
      <Button size="sm" variant="ghost" onClick={() => onChange([...rows, { ...empty }])}>
        {t('iskania.settings.add_row', { defaultValue: 'Add' })}
      </Button>
    </div>
  );
}
