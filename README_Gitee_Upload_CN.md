# Safety First Studio：Gitee 上传手册（中文，手把手）

本手册只针对 `release/Safety_First` 目录，不包含 codex 中间文件。

---

## 1. 先确认目录

在 Windows PowerShell 执行：

```powershell
cd "f:\dummy\1.Dummy V2任同学整理(2)\1.Dummy V2任同学整理\2.Firmware\dummy-ref-core-fw\.codex_tmp\dummyurdf2_stage\release\Safety_First"
```

> 后续所有 git 命令都在这个目录执行。

---

## 2. 初始化本地仓库

```powershell
git init
git branch -M main
git add .
git commit -m "feat: Safety First Studio rviz auto config + docs"
```

---

## 3. 绑定 Gitee 远端并上传（HTTPS）

目标仓库：

`https://gitee.com/gustephen/safety_-first_-studio`

执行：

```powershell
git remote add origin https://gitee.com/gustephen/safety_-first_-studio.git
git push -u origin main
```

输入用户名和密码时，Gitee 可能要求 PAT（私人令牌）而不是账号密码。

---

## 4. 推荐：改用 SSH 上传

### 4.1 生成 SSH key（若没有）

```powershell
ssh-keygen -t ed25519 -C "your_email@example.com"
```

### 4.2 拷贝公钥并加到 Gitee

```powershell
type $env:USERPROFILE\.ssh\id_ed25519.pub
```

复制输出，到 Gitee：`设置 -> SSH公钥` 新增。

### 4.3 改远端地址并推送

```powershell
git remote set-url origin git@gitee.com:gustephen/safety_-first_-studio.git
git push -u origin main
```

---

## 5. 如果远端仓库不是空仓库

```powershell
git pull --rebase origin main
git push -u origin main
```

如有冲突，先解决冲突再 `git rebase --continue`，最后再 push。

---

## 6. 如何确认没上传到不该上传的内容

提交前先检查：

```powershell
git status
git ls-files
```

你应该看到核心目录：

- `config/`
- `teacher_console/`
- `README_*.md`
- `Safety_First_Studio.desktop`

不应出现：

- `.codex_tmp`
- `__pycache__`
- `logs/`
- `*.diff`
- `*.zip`

---

## 7. 常见报错

### 1) `Authentication failed`
- HTTPS 下请改用 PAT。
- 或直接切 SSH。

### 2) `remote already exists`

```powershell
git remote remove origin
git remote add origin https://gitee.com/gustephen/safety_-first_-studio.git
```

### 3) `failed to push some refs`

先拉取再推送：

```powershell
git pull --rebase origin main
git push -u origin main
```
