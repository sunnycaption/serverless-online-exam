#!/usr/bin/env bash
# Đẩy kho mã nguồn lên GitHub.
#
# Dùng khi Claude không đẩy được (chưa kết nối GitHub trong cài đặt claude.ai).
# Chạy trên máy của bạn, trong thư mục gốc của dự án:
#
#   bash scripts/push-to-github.sh
#
# Script này KHÔNG hỏi mật khẩu hay token. Việc xác thực do Git và GitHub CLI
# tự xử lý, nên không có thông tin bí mật nào đi qua đây.
set -euo pipefail

REPO_NAME="${REPO_NAME:-serverless-online-exam}"
VISIBILITY="${VISIBILITY:-private}"   # private hoặc public

echo "=== Kiểm tra trước khi đẩy ==="

[ -d .git ] || { echo "LỖI: không phải thư mục git. Hãy chạy ở thư mục gốc dự án." >&2; exit 1; }

# Chặn trường hợp lỡ commit thông tin bí mật.
echo -n "Quét thông tin bí mật... "
if git grep -I -nE "AKIA[0-9A-Z]{16}|ASIA[0-9A-Z]{16}|-----BEGIN [A-Z ]*PRIVATE KEY-----" -- . >/dev/null 2>&1; then
  echo "PHÁT HIỆN!"
  echo "LỖI: có vẻ đã commit khoá AWS hoặc private key. Dừng lại để bạn kiểm tra." >&2
  exit 1
fi
echo "sạch"

if [ -n "$(git status --porcelain)" ]; then
  echo "Còn thay đổi chưa commit:"
  git status --short
  read -r -p "Commit tất cả rồi đẩy? [y/N] " yn
  [ "$yn" = "y" ] || [ "$yn" = "Y" ] || { echo "Đã dừng."; exit 1; }
  git add -A
  git commit -q -m "chore: cập nhật trước khi đẩy lên GitHub"
fi

echo "Nhánh hiện tại: $(git rev-parse --abbrev-ref HEAD)"
echo "Số commit:      $(git log --oneline | wc -l)"
echo "Số tệp:         $(git ls-files | wc -l)"
echo

if git remote get-url origin >/dev/null 2>&1; then
  echo "=== Đã có remote origin: $(git remote get-url origin) ==="
  git push -u origin "$(git rev-parse --abbrev-ref HEAD)"
  echo "Xong."
  exit 0
fi

# Cách 1: dùng GitHub CLI, tự tạo kho luôn.
if command -v gh >/dev/null 2>&1 && gh auth status >/dev/null 2>&1; then
  echo "=== Tạo kho bằng GitHub CLI (${VISIBILITY}) ==="
  gh repo create "${REPO_NAME}" --"${VISIBILITY}" --source=. --remote=origin --push
  echo
  echo "Xong. Đường dẫn kho:"
  gh repo view --json url -q .url
  exit 0
fi

# Cách 2: tạo kho thủ công trên web rồi dán URL.
cat <<EOF
=== GitHub CLI chưa sẵn sàng, làm thủ công ===

1. Mở https://github.com/new
2. Repository name: ${REPO_NAME}
3. Chọn Private (khuyến nghị cho đồ án)
4. KHÔNG tích "Add a README file" (kho này đã có sẵn README)
5. Bấm Create repository, rồi copy đường dẫn kho

EOF
read -r -p "Dán đường dẫn kho vào đây: " REPO_URL
[ -n "${REPO_URL}" ] || { echo "Không có đường dẫn. Đã dừng." >&2; exit 1; }

git remote add origin "${REPO_URL}"
git push -u origin "$(git rev-parse --abbrev-ref HEAD)"
echo
echo "Xong. Kiểm tra lại tại: ${REPO_URL}"
