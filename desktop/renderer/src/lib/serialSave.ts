// 자동 저장을 한 줄로 세운다. 보내는 중에 또 바뀌면 끝난 뒤 그동안의 마지막 값 하나만 보낸다:
// 요청이 겹치지 않으니 순서가 꼬이지 않고, 빠르게 여러 번 눌러도 마지막 상태가 저장된다.
// 성공·실패는 더 보낼 값이 없을 때 한 번만 알린다. saved 는 이번에 저장된 값을 merge 로 모은 것(부분 값을 보내는 곳에서 쓴다).
// 실패한 값은 그 뒤에 바뀐 값과 합쳐 다시 보낸다(뒤의 값이 이긴다).
export interface SerialSaver<T> {
  save(v: T): void;
  busy(): boolean;
}

export function serialSaver<T, R>(
  send: (v: T) => Promise<R>,
  on: { done: (r: R, v: T, saved: T) => void; fail: (e: unknown, v: T, saved: T | undefined) => void },
  merge: (older: T, newer: T) => T = (_a, b) => b,
): SerialSaver<T> {
  let running = false;
  let next: { v: T } | null = null;
  const loop = async (first: T) => {
    running = true;
    let cur = first;
    let saved: T | undefined;
    for (;;) {
      let r: R;
      try {
        r = await send(cur);
      } catch (e) {
        if (next) { cur = merge(cur, next.v); next = null; continue; }
        running = false;
        on.fail(e, cur, saved);
        return;
      }
      saved = saved === undefined ? cur : merge(saved, cur);
      if (next) { cur = next.v; next = null; continue; }
      running = false;
      on.done(r, cur, saved);
      return;
    }
  };
  return {
    save(v: T) {
      if (running) { next = { v: next ? merge(next.v, v) : v }; return; }
      void loop(v);
    },
    busy: () => running,
  };
}
