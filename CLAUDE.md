# 누드TV 안내봇 작업 규칙

이 폴더(`~/nudetv-bot`, 옛 경로 `~/Downloads/mybot`)는 여러 Claude 세션이 함께 씁니다.
서로의 작업을 덮어쓰지 않도록 아래 규칙을 지켜 주세요.

## ⚠️ 2026-12-12부터 봇은 깃허브(Actions)에서 돕니다
- 맥미니의 launchd(`com.nudetv.bot`, `com.hwangso.*`)는 꺼 두고(disable) 다시 켜지 않습니다. 맥에서 켜면 깃허브와 동시에 돌아 텔레그램 충돌이 납니다.
- 코드 수정 → 커밋 → `main`에 푸시하면 다음 이어 실행(최대 약 6시간 뒤, 바로 적용하려면 실행 중인 작업 취소)부터 반영됩니다.
- 데이터(DB·기록)는 비공개 저장소 `nudetv-bot-data`에 10분마다 저장, 실행 로그는 거기 `last_run.log`.
- 맥으로 되돌리기: 깃허브 워크플로를 끄고(`gh workflow disable bot -R yudaepyo1980-lgtm/nudetv-bot`) 실행 종료를 기다린 뒤, 데이터 저장소의 최신 파일을 받아 놓고 `launchctl enable` + `bootstrap`.

## 봇 실행
- 봇은 macOS launchd(`com.nudetv.bot`)가 켜고 관리합니다. **`nohup`, `pkill`, `python bot.py`로 직접 켜지 마세요.** 두 개가 돌면 텔레그램 충돌이 납니다.
- 다시 켜려면 `./restart.sh` (문법 검사 후 재시작). 로그는 `~/Library/Logs/nudetv-bot.log`.
- 이미 실행 중에 `python bot.py`를 하면 잠금(`singleton.py`) 때문에 바로 종료됩니다.

## 수정 전
- `git status`로 다른 세션의 수정 중인 파일이 있는지 먼저 확인합니다. 남이 수정 중인 파일(변경 표시 `M`)은 같은 부분을 건드리지 않습니다.
- 한 번에 한 세션만 `bot.py`의 같은 기능을 고칩니다.

## 수정 후
- 바꾼 파일만 골라 커밋합니다. `git add -A`로 남의 작업까지 묶지 않습니다. 커밋 메시지 끝에 `Co-Authored-By` 줄을 넣습니다.
- `.env`, `chat.db`, `notice.json`, 토큰은 커밋하지 않습니다(`.gitignore`가 막아 줍니다).
- 봇 설정 값은 `.env`에서만 바꾸고, 값은 대화에 적지 않습니다.

## 담당
- 메뉴·스코어·공지·이모지 팩: "텔레그램 봇 기본 구성" 세션
- 스포츠토론 글 분류·추천픽: "스포츠토론 카테고리 통합" 세션
- 그룹방 순위·환영·AI 대화: "텔레그램 봇 버튼 모바일 화면 잘림" 세션
