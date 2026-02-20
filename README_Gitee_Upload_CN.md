# Safety First Studio Gitee 上传手册（中文，手把手）

本手册只针对 `release/Safety_First` 目录，目标是把该目录作为仓库根上传到 Gitee。

## 1. 进入正确目录

```powershell
cd "f:\dummy\1.Dummy V2任同学整理(2)\1.Dummy V2任同学整理\2.Firmware\dummy-ref-core-fw\.codex_tmp\dummyurdf2_stage\release\Safety_First"
```

注意：不要在 `release` 或更上层执行 `git init`，否则会把不该上传的目录一起带上去。

## 2. 上传前完整性检查（先做）

```powershell
Test-Path .\teacher_console\core\rviz_profile_builder.py
```

输出必须是 `True`。如果是 `False`，先补齐文件再上传。

可选检查：

```powershell
python -c "import teacher_console.core.rviz_profile_builder as m; print(m.__file__)"
```

## 3. 初始化本地仓库

```powershell
git init
git branch -M main
git add .
git commit -m "feat: Safety First Studio updates"
```

## 4. 绑定远端并首次推送（HTTPS）

```powershell
git remote add origin https://gitee.com/gustephen/safety_-first_-studio.git
git push -u origin main
```

如果提示认证失败，请在 Gitee 里使用个人访问令牌（PAT）作为密码。

## 5. 推荐 SSH 方式（长期更稳定）

```powershell
git remote set-url origin git@gitee.com:gustephen/safety_-first_-studio.git
git push -u origin main
```

如果还没配 SSH：
1. 生成密钥：`ssh-keygen -t ed25519 -C "your_email"`
2. 把公钥内容复制到 Gitee SSH Keys。
3. 测试：`ssh -T git@gitee.com`

## 6. 远端仓库已存在提交时

```powershell
git pull --rebase origin main
git push -u origin main
```

## 7. 上传内容核查

```powershell
git status
git ls-files
```

远端应包含：
1. `config/`
2. `teacher_console/`
3. `README_*.md`
4. `Safety_First_Studio.desktop`

远端不应包含：
1. `.codex_tmp/`
2. `__pycache__/`
3. `logs/`
4. `*.diff`
5. `*.zip`

## 8. 常见失败处理
1. `fatal: repository not found`
   - 检查远端 URL 是否与仓库地址完全一致。
2. `Permission denied (publickey)`
   - SSH 公钥未加到 Gitee，或当前终端未加载私钥。
3. `non-fast-forward`
   - 先执行 `git pull --rebase origin main` 再 push。
4. 上传后文件不全
   - 检查是否在错误目录执行了 `git init`。
