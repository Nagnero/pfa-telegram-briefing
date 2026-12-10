// Python·코어 위치 정하기. 두 가지 실행이 있다.
// - 설치된 앱(packaged): resources/python/python.exe(묶음 안의 Python), resources/pfa/{core,backend}(코어). PFA_PYTHON 은 보지 않는다.
// - 개발 실행: 저장소의 backend, Python 은 PFA_PYTHON → conda 환경 pfa.
// Electron 없이 시험할 수 있게 main.js 와 분리했다(test/locate.test.js).
const path = require('node:path');

/**
 * @param {{packaged: boolean, resourcesPath?: string, devRoot: string, env?: object, home: string}} o
 * @returns {{kind: 'installed'|'source', root: string, bridgeScript: string, python: string, missingDetail: (p: string) => string}}
 */
function layout({ packaged, resourcesPath, devRoot, env = {}, home }) {
  if (packaged) {
    const root = path.join(resourcesPath, 'pfa');
    return {
      kind: 'installed',
      root,
      bridgeScript: path.join(root, 'backend', 'bridge.py'),
      python: path.join(resourcesPath, 'python', 'python.exe'),
      missingDetail: (p) => `찾아본 위치: ${p}\n설치가 손상된 것 같습니다. PFA 를 다시 설치해 주세요.`,
    };
  }
  return {
    kind: 'source',
    root: devRoot,
    bridgeScript: path.join(devRoot, 'backend', 'bridge.py'),
    python: env.PFA_PYTHON || path.join(home, 'anaconda3', 'envs', 'pfa', 'python.exe'),
    missingDetail: (p) => `찾아본 위치: ${p}\n다른 위치라면 환경변수 PFA_PYTHON 에 python.exe 경로를 지정해 주세요.`,
  };
}

module.exports = { layout };
