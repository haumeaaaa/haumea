import { useEffect, useId, useRef, useState } from 'react';
import type { DurationUnit, DurationValue } from '../types';
import {
  DURATION_PRESETS,
  DURATION_UNITS,
  describeDuration,
  findPresetId,
  validateDuration,
  type PresetId,
} from '../lib/duration';

interface DurationSelectorProps {
  value: DurationValue;
  onChange: (value: DurationValue) => void;
  disabled?: boolean;
  label?: string;
}

function parseAmount(text: string): number {
  if (text.trim() === '') return Number.NaN;
  return Number(text);
}

export function DurationSelector({ value, onChange, disabled = false, label = 'Duração personalizada' }: DurationSelectorProps) {
  const idPrefix = useId();
  const activePreset: PresetId | null = findPresetId(value);
  const validation = validateDuration(value);
  const [amountText, setAmountText] = useState<string>(() =>
    value.permanent ? '1' : String(value.amount),
  );
  const lastEmitted = useRef<number>(value.amount);

  // Re-sync the text field when the value changes externally (preset click, reset).
  useEffect(() => {
    if (Object.is(value.amount, lastEmitted.current)) return;
    lastEmitted.current = value.amount;
    setAmountText(Number.isFinite(value.amount) ? String(value.amount) : '');
  }, [value.amount]);

  const handlePreset = (id: PresetId): void => {
    const preset = DURATION_PRESETS.find((p) => p.id === id);
    if (!preset) return;
    lastEmitted.current = preset.value.amount;
    if (!preset.value.permanent) setAmountText(String(preset.value.amount));
    onChange({ ...preset.value });
  };

  const handleAmount = (text: string): void => {
    setAmountText(text);
    const amount = parseAmount(text);
    lastEmitted.current = amount;
    onChange({ amount, unit: value.unit, permanent: false });
  };

  const handleUnit = (unit: DurationUnit): void => {
    onChange({ amount: value.amount, unit, permanent: false });
  };

  const amountId = `${idPrefix}-amount`;
  const unitId = `${idPrefix}-unit`;
  const errorId = `${idPrefix}-error`;

  return (
    <div className={`duration-selector${disabled ? ' is-disabled' : ''}`}>
      <div className="preset-grid" role="group" aria-label="Presets de duração">
        {DURATION_PRESETS.map((preset) => {
          const selected = activePreset === preset.id;
          return (
            <button
              key={preset.id}
              type="button"
              className={`preset-btn${selected ? ' is-active' : ''}${preset.id === 'perm' ? ' preset-perm' : ''}`}
              aria-pressed={selected}
              onClick={() => handlePreset(preset.id)}
              disabled={disabled}
            >
              {preset.id === 'perm' ? <span className="preset-infinity" aria-hidden="true">∞</span> : null}
              {preset.label}
            </button>
          );
        })}
      </div>

      <div className="duration-custom">
        <div className="field">
          <label htmlFor={amountId} className="field-label">
            {label}
          </label>
          <div className="duration-inputs">
            <input
              id={amountId}
              className="input amount-input"
              type="number"
              min={1}
              step={1}
              inputMode="numeric"
              placeholder="Qtd."
              value={amountText}
              onChange={(event) => handleAmount(event.target.value)}
              disabled={disabled}
              aria-invalid={!validation.valid}
              aria-describedby={!validation.valid ? errorId : undefined}
            />
            <select
              id={unitId}
              className="input unit-select"
              value={value.unit}
              onChange={(event) => handleUnit(event.target.value as DurationUnit)}
              disabled={disabled}
              aria-label="Unidade de duração"
            >
              {DURATION_UNITS.map((unit) => (
                <option key={unit.value} value={unit.value}>
                  {unit.label}
                </option>
              ))}
            </select>
          </div>
        </div>
        <p className="duration-summary">
          <span className="duration-summary-label">Validade:</span>{' '}
          <strong>{describeDuration(value)}</strong>
        </p>
      </div>

      {!validation.valid ? (
        <p id={errorId} className="field-error" role="alert">
          {validation.error}
        </p>
      ) : null}
    </div>
  );
}
