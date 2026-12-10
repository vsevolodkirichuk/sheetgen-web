import { useMemo, useRef, useState, type FormEvent } from 'react';
import { formatBytes } from '../domain/format';
import { MATERIALS, ORIENTATIONS, OUTPUTS, SHEETS, STANDARDS } from '../domain/reference';
import { sampleById, type SamplePart } from '../domain/samples';
import type { ApiError, DrawingParams, OutputFormat, Part, TitleBlock } from '../domain/types';
import { hasErrors, validateDrawingForm, type DrawingFormValues } from '../domain/validation';
import { FileDrop } from './FileDrop';
import { SamplePicker } from './SamplePicker';
import { Button } from './ui/Button';
import { SelectField, TextField } from './ui/Field';
import { Segmented } from './ui/Segmented';
import styles from './DrawingForm.module.css';

export interface DrawingFormSubmit {
  source: { kind: 'upload'; file: File } | { kind: 'sample'; sampleId: string } | null;
  params: DrawingParams;
}

interface DrawingFormProps {
  mode: 'create' | 'edit';
  initialParams: DrawingParams;
  /** В режиме редактирования — уже загруженная модель. */
  part?: Part;
  submitting: boolean;
  serverError: ApiError | null;
  submitLabel: string;
  onSubmit: (data: DrawingFormSubmit) => void;
  onCancel: () => void;
}

type Values = Omit<DrawingFormValues, 'file'> & { file: File | null };

export function DrawingForm({
  mode,
  initialParams,
  part,
  submitting,
  serverError,
  submitLabel,
  onSubmit,
  onCancel,
}: DrawingFormProps) {
  const [values, setValues] = useState<Values>({
    source: part?.source ?? 'upload',
    file: null,
    sampleId: part?.sampleId ?? null,
    params: initialParams,
  });
  const [touched, setTouched] = useState<Record<string, boolean>>({});
  const [submitted, setSubmitted] = useState(false);
  const summaryRef = useRef<HTMLDivElement>(null);

  const clientErrors = useMemo(() => validateDrawingForm(values, mode), [values, mode]);
  const serverFieldErrors = serverError?.fieldErrors ?? {};
  const errorFor = (key: string) =>
    submitted || touched[key]
      ? (clientErrors[key] ?? serverFieldErrors[key])
      : serverFieldErrors[key];

  const sample = values.sampleId ? sampleById(values.sampleId) : undefined;
  const allowedStandards =
    values.source === 'sample' && sample ? sample.standards : STANDARDS.map((s) => s.id);

  const touch = (key: string) => setTouched((t) => (t[key] ? t : { ...t, [key]: true }));
  const setParams = (patch: Partial<DrawingParams>) =>
    setValues((v) => ({ ...v, params: { ...v.params, ...patch } }));
  const setTitle = (patch: Partial<TitleBlock>) =>
    setValues((v) => ({
      ...v,
      params: { ...v.params, titleBlock: { ...v.params.titleBlock, ...patch } },
    }));

  const pickSample = (s: SamplePart) => {
    touch('sample');
    setValues((v) => ({
      ...v,
      sampleId: s.id,
      params: {
        ...v.params,
        standard: s.standards.includes(v.params.standard) ? v.params.standard : s.standards[0],
        titleBlock: { ...v.params.titleBlock, name: v.params.titleBlock.name || s.name },
      },
    }));
  };

  const toggleOutput = (id: OutputFormat, on: boolean) => {
    touch('outputs');
    const set = new Set(values.params.outputs);
    if (on) set.add(id);
    else set.delete(id);
    setParams({ outputs: OUTPUTS.map((o) => o.id).filter((o) => set.has(o)) });
  };

  const handleSubmit = (e: FormEvent) => {
    e.preventDefault();
    setSubmitted(true);
    if (hasErrors(clientErrors)) {
      // фокус на сводку ошибок: её зачитает экранный диктор
      requestAnimationFrame(() => summaryRef.current?.focus());
      return;
    }
    let source: DrawingFormSubmit['source'] = null;
    if (mode === 'create') {
      source =
        values.source === 'upload' && values.file
          ? { kind: 'upload', file: values.file }
          : values.sampleId
            ? { kind: 'sample', sampleId: values.sampleId }
            : null;
    }
    onSubmit({ source, params: values.params });
  };

  const summaryErrors = submitted
    ? Object.values({ ...serverFieldErrors, ...clientErrors }).filter(Boolean)
    : [];
  const tb = values.params.titleBlock;

  return (
    <form className={styles.form} onSubmit={handleSubmit} noValidate>
      {(summaryErrors.length > 0 || (serverError && !serverError.fieldErrors)) && (
        <div className={styles.summary} ref={summaryRef} tabIndex={-1} role="alert">
          <p className={styles.summaryTitle}>
            {summaryErrors.length > 0
              ? 'Чертёж пока не построить — исправьте поля:'
              : 'Не получилось сохранить'}
          </p>
          {summaryErrors.length > 0 ? (
            <ul>
              {summaryErrors.map((m) => (
                <li key={m}>{m}</li>
              ))}
            </ul>
          ) : (
            <p>{serverError?.message}</p>
          )}
        </div>
      )}

      <section className={styles.section} aria-labelledby="sec-model">
        <h2 id="sec-model" className="section-title">
          Модель
        </h2>
        {mode === 'edit' && part ? (
          <p className={styles.partInfo}>
            <span className={styles.partName}>{part.filename}</span>
            <span className="muted">
              {formatBytes(part.sizeBytes)},{' '}
              {part.source === 'sample' ? 'деталь из примеров' : 'загружена вами'}. Модель не
              меняется — чтобы построить лист другой детали, создайте новый чертёж.
            </span>
          </p>
        ) : (
          <>
            <Segmented<'upload' | 'sample'>
              legend="Откуда взять модель"
              name="source"
              value={values.source}
              onChange={(v) => setValues((s) => ({ ...s, source: v }))}
              options={[
                { value: 'upload', label: 'Своя модель' },
                { value: 'sample', label: 'Деталь из примеров' },
              ]}
            />
            {values.source === 'upload' ? (
              <>
                <FileDrop
                  file={values.file}
                  onChange={(file) => {
                    touch('file');
                    setValues((v) => ({ ...v, file }));
                  }}
                  error={errorFor('file')}
                />
                <p className={styles.note}>
                  Файл сохраняется по SHA-1 содержимого и передаётся в изолированный воркер
                  sheetgen. Повторное построение с теми же параметрами отдаётся из кэша.
                </p>
              </>
            ) : (
              <SamplePicker
                value={values.sampleId}
                onChange={pickSample}
                error={errorFor('sample')}
              />
            )}
          </>
        )}
      </section>

      <section className={styles.section} aria-labelledby="sec-sheet">
        <h2 id="sec-sheet" className="section-title">
          Оформление листа
        </h2>
        <div className={styles.grid}>
          <div className={styles.wide}>
            <Segmented
              legend="Стандарт"
              name="standard"
              value={values.params.standard}
              onChange={(v) => {
                touch('standard');
                setParams({ standard: v });
              }}
              options={STANDARDS.map((s) => ({
                value: s.id,
                label: s.label,
                disabled: !allowedStandards.includes(s.id),
              }))}
              hint={
                values.source === 'sample' && sample && sample.standards.length === 1
                  ? `Для этой детали в примерах есть лист только по ${sample.standards[0] === 'GOST' ? 'ГОСТ' : sample.standards[0]}.`
                  : STANDARDS.find((s) => s.id === values.params.standard)?.hint
              }
              error={errorFor('standard')}
            />
          </div>
          <SelectField
            label="Формат листа"
            value={values.params.sheet}
            options={SHEETS.map((s) => ({ value: s.id, label: s.label }))}
            onChange={(e) => setParams({ sheet: e.target.value as DrawingParams['sheet'] })}
            error={errorFor('sheet')}
          />
          <SelectField
            label="Ориентация"
            value={values.params.orientation}
            options={ORIENTATIONS.map((o) => ({ value: o.id, label: o.label }))}
            onChange={(e) =>
              setParams({ orientation: e.target.value as DrawingParams['orientation'] })
            }
            error={errorFor('orientation')}
          />
          <fieldset
            className={styles.outputs}
            aria-describedby={errorFor('outputs') ? 'outputs-error' : undefined}
          >
            <legend className={styles.legend}>Файлы для скачивания</legend>
            <div className={styles.checks}>
              {OUTPUTS.map((o) => (
                <label key={o.id} className={styles.check}>
                  <input
                    type="checkbox"
                    checked={values.params.outputs.includes(o.id)}
                    onChange={(e) => toggleOutput(o.id, e.target.checked)}
                  />
                  {o.label}
                </label>
              ))}
            </div>
            {errorFor('outputs') && (
              <p id="outputs-error" className={styles.error}>
                {errorFor('outputs')}
              </p>
            )}
          </fieldset>
        </div>
      </section>

      <section className={styles.section} aria-labelledby="sec-title">
        <h2 id="sec-title" className="section-title">
          Основная надпись
        </h2>
        <div className={styles.grid}>
          <TextField
            label="Наименование"
            required
            value={tb.name}
            maxLength={80}
            onChange={(e) => setTitle({ name: e.target.value })}
            onBlur={() => touch('name')}
            error={errorFor('name')}
            hint="Например: Фланец, Вал ведущий"
          />
          <TextField
            label="Обозначение"
            value={tb.designation}
            onChange={(e) => setTitle({ designation: e.target.value })}
            onBlur={() => touch('designation')}
            error={errorFor('designation')}
            hint="Например: SGW.01.001"
          />
          <SelectField
            label="Материал"
            value={tb.material}
            options={MATERIALS.map((m) => ({ value: m.id, label: m.label }))}
            onChange={(e) => setTitle({ material: e.target.value as TitleBlock['material'] })}
            error={errorFor('material')}
            hint="По материалу считается масса детали"
          />
          <TextField
            label="Разработчик"
            value={tb.developer}
            autoComplete="family-name"
            onChange={(e) => setTitle({ developer: e.target.value })}
            onBlur={() => touch('developer')}
            error={errorFor('developer')}
          />
          <TextField
            label="Организация"
            value={tb.organization}
            autoComplete="organization"
            onChange={(e) => setTitle({ organization: e.target.value })}
            onBlur={() => touch('organization')}
            error={errorFor('organization')}
          />
        </div>
      </section>

      <div className={styles.actions}>
        <Button type="submit" loading={submitting}>
          {submitLabel}
        </Button>
        <Button variant="secondary" onClick={onCancel} disabled={submitting}>
          Отмена
        </Button>
      </div>
    </form>
  );
}
