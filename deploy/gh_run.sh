#!/bin/sh
# GitHub Actions 실행용: 데이터 복원 → 봇 약 5시간 55분 실행 → 데이터 저장.
# 비밀 값(.env 내용, 데이터 저장소 주소와 열쇠)은 저장소의 Secrets 에서만 가져옵니다.
set -e
export TZ=Asia/Seoul
mkdir -p ~/.ssh
# 열쇠는 줄바꿈이 깨지기 쉬워서 한 줄짜리 base64 로 넣어 두었다가 여기서 풀어 씀 (원래 형태의 열쇠도 허용)
case "$DATA_DEPLOY_KEY" in
  *"BEGIN OPENSSH"*) printf '%s\n' "$DATA_DEPLOY_KEY" > ~/.ssh/data_key ;;
  *) printf '%s' "$DATA_DEPLOY_KEY" | tr -d ' \n\r' | base64 -d > ~/.ssh/data_key ;;
esac
chmod 600 ~/.ssh/data_key
ssh-keygen -y -f ~/.ssh/data_key >/dev/null || { echo "열쇠 형식이 올바르지 않아요 (DATA_DEPLOY_KEY 를 다시 만들어 주세요)"; exit 1; }
export GIT_SSH_COMMAND="ssh -i $HOME/.ssh/data_key -o IdentitiesOnly=yes -o StrictHostKeyChecking=accept-new"
git clone --depth 1 "git@github.com:${DATA_REPO}.git" /tmp/data
printf '%s\n' "$DOTENV" > .env
cp -a /tmp/data/files/. . 2>/dev/null || true   # 이미지·이모지 번호·DB·기록 파일을 원래 자리로

# 데이터 저장소에 올리기. 다른 곳에서 먼저 올린 게 있으면 합치고, 같은 파일이 겹치면 지금 돌고 있는 봇의 상태를 쓴다.
push_data() {
  git push -q origin HEAD 2>/dev/null && return 0
  git fetch -q origin || return 1
  if ! git -c user.name=bot -c user.email=bot@users.noreply.github.com rebase -q -X theirs '@{u}' >/dev/null 2>&1; then
    git rebase --abort 2>/dev/null || true
    git -c user.name=bot -c user.email=bot@users.noreply.github.com merge -q -s ours -m "data 합침" '@{u}' >/dev/null 2>&1 || return 1
  fi
  git push -q origin HEAD 2>/dev/null
}

save() {
  git -C /tmp/data rebase --abort 2>/dev/null || true     # 지난번 합치기가 도중에 멈췄으면 먼저 푼다 (안 풀면 그 뒤 저장이 전부 막힌다)
  python deploy/gh_save.py /tmp/data/files
  tail -n 300 /tmp/bot.log > /tmp/data/last_run.log 2>/dev/null || true   # 점검용 로그는 비공개 데이터 저장소에만 둠
  cd /tmp/data
  git add -A
  git -c user.name=bot -c user.email=bot@users.noreply.github.com commit -qm "data $(date +%m-%d_%H:%M)" || true
  push_data || { sleep 5; push_data; } || echo "$(date +%H:%M) 상태 저장 실패 - 다음 차례에 다시 시도"
  cd - >/dev/null
}
trap save EXIT
( while true; do sleep 600; save; done ) &   # 10분마다 중간 저장 (갑자기 끊겨도 최대 10분 치만 잃음)
# 봇 출력은 공개되는 실행 기록에 남지 않게 파일로만 보냄
rc=0
timeout 21300 python -u bot.py > /tmp/bot.log 2>&1 || rc=$?
echo "봇 종료 코드: $rc (124 = 정해진 시간이 다 되어 정상 종료)"
exit 0
