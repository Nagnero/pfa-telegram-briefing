// 실행 인자 --open=<대상> 해석. 허용 목록에 있는 값만 화면 주소의 # 뒤로 바꾼다(화면 쪽 통로는 늘리지 않는다).
// 대상 → 화면: telegram·ai·brief·notify·interests 는 설정의 그 구역, channels 는 채널 화면, briefing 은 브리핑 화면(첫 수집 뒤의 채널 확인도 여기에 뜬다).
const TARGETS = {
  telegram: '#/settings/telegram',
  channels: '#/channels',
  briefing: '#/briefing',
  interests: '#/settings/interests',
  brief: '#/settings/brief',
  notify: '#/settings/notify',
  ai: '#/settings/ai',
};

/** argv(실행 인자 배열) → 화면 주소의 # 부분. 인자가 없거나 허용 목록 밖이면 null. 같은 인자가 여럿이면 마지막 것 */
function openHash(argv) {
  if (!Array.isArray(argv)) return null;
  let hash = null;
  for (const a of argv) {
    if (typeof a !== 'string' || !a.startsWith('--open=')) continue;
    const v = a.slice('--open='.length);
    hash = Object.prototype.hasOwnProperty.call(TARGETS, v) ? TARGETS[v] : null;
  }
  return hash;
}

module.exports = { TARGETS, openHash };
