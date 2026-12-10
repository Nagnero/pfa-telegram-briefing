// 관심 지도 입력. 첫 실행(관심 종목·섹터·매크로)과 설정(전부)이 함께 쓴다. 저장은 /api/interests.
// 종목은 이름을 적고, 섹터·매크로는 선택지에서 고른다(목록에 없는 것은 직접 추가).
import { useQuery } from '@tanstack/react-query';
import { api, qk } from '../api/client';
import type { Interests } from '../api/types';
import { OptionPicker } from './OptionPicker';
import { TokenInput } from './TokenInput';

export type ListKey = 'stocks' | 'sectors' | 'macro';

export const INTEREST_FIELDS: { key: ListKey; label: string; placeholder: string; pick?: 'sectors' | 'macro' }[] = [
  { key: 'stocks', label: '관심 종목', placeholder: 'SK하이닉스' },
  { key: 'sectors', label: '섹터', placeholder: '', pick: 'sectors' },
  { key: 'macro', label: '매크로', placeholder: '', pick: 'macro' },
];

export const EMPTY_INTERESTS: Interests = { macro: [], sectors: [], stocks: [], briefing_items: 10 };

export function useInterestOptions() {
  return useQuery({ queryKey: qk.interestOptions, queryFn: api.interestOptions, staleTime: Infinity });
}

/** 한 칸: 종목은 이름 입력, 섹터·매크로는 선택지 */
export function InterestInput({ field, idPrefix, value, onChange }: {
  field: (typeof INTEREST_FIELDS)[number]; idPrefix: string; value: Interests; onChange: (v: Interests) => void;
}) {
  const opts = useInterestOptions();
  const id = `${idPrefix}-${field.key}`;
  if (field.pick) {
    return (
      <OptionPicker id={id} label={field.label} groups={opts.data?.[field.pick] ?? []} value={value[field.key]}
        onChange={(v) => onChange({ ...value, [field.key]: v })} />
    );
  }
  return (
    <TokenInput id={id} label={field.label} value={value[field.key]} placeholder={field.placeholder}
      onChange={(v) => onChange({ ...value, [field.key]: v })} />
  );
}

export function InterestsFields({ value, onChange, keys }: {
  value: Interests; onChange: (v: Interests) => void; keys: ListKey[];
}) {
  return (
    <>
      {INTEREST_FIELDS.filter((f) => keys.includes(f.key)).map((f) => (
        <div className="field" key={f.key}>
          {f.pick ? <span className="field-l" id={`int-${f.key}-l`}>{f.label}</span> : <label htmlFor={`int-${f.key}`}>{f.label}</label>}
          <InterestInput field={f} idPrefix="int" value={value} onChange={onChange} />
        </div>
      ))}
    </>
  );
}
