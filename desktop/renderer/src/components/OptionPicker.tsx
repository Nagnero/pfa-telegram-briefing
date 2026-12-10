// 섹터·매크로 고르기: 묶음별 선택지 단추(누르면 넣고 다시 누르면 뺀다) + 목록에 없는 이름은 '직접 추가'.
// 선택지는 코어(/api/interests/options, core/pfa/catalog.py)가 준다. 첫 실행과 설정이 함께 쓴다.
import type { OptionGroup } from '../api/types';
import { TokenInput } from './TokenInput';

export function OptionPicker({ id, label, groups, value, onChange }: {
  id: string; label: string; groups: readonly OptionGroup[]; value: readonly string[]; onChange: (v: string[]) => void;
}) {
  const known = new Set(groups.flatMap((g) => g.options));
  const custom = value.filter((v) => !known.has(v));
  const toggle = (o: string) => onChange(value.includes(o) ? value.filter((x) => x !== o) : [...value, o]);
  return (
    <div className="opts" id={id} role="group" aria-label={label}>
      {groups.map((g) => (
        <div className="opt-g" key={g.group}>
          <span className="opt-gl">{g.group}</span>
          <div className="opt-cs">
            {g.options.map((o) => {
              const on = value.includes(o);
              return (
                <button type="button" key={o} className="opt" aria-pressed={on} data-opt={o} onClick={() => toggle(o)}>
                  {on && <i className="ico ico-check" aria-hidden="true" />}{o}
                </button>
              );
            })}
          </div>
        </div>
      ))}
      <div className="opt-g">
        <span className="opt-gl">직접 추가</span>
        <div className="opt-cs">
          <div className="w-full max-w-90">
            <TokenInput id={`${id}-custom`} label={`${label} 직접 추가`} value={custom}
              onChange={(c) => onChange([...value.filter((v) => known.has(v)), ...c])} />
          </div>
        </div>
      </div>
    </div>
  );
}
