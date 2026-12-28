export default {
  helpContent: {
    title: 'SSH证书颁发机构',
    subtitle: '管理用于用户和主机认证的SSH CA',
    overview: '按照OpenSSH标准创建和管理SSH证书颁发机构。SSH CA消除了分发单独公钥的需要，服务器和用户信任CA，由CA签发证书来授予访问权限。',
    sections: [
      {
        title: 'CA类型',
        items: [
          { label: 'User CA', text: '签发用于SSH登录的用户证书。服务器信任此CA并接受其签发的任何证书。' },
          { label: 'Host CA', text: '签发用于证明服务器身份的主机证书。客户端信任此CA以验证连接的是正确的服务器。' },
        ]
      },
      {
        title: '密钥算法',
        items: [
          { label: 'Ed25519', text: '现代、快速、密钥小巧（256位）。推荐用于新部署。' },
          { label: 'ECDSA P-256 / P-384 / P-521', text: '椭圆曲线密钥，广泛支持。安全性和兼容性的良好平衡。' },
          { label: 'RSA 4096', text: '传统算法，始终为 4096 位。与旧系统的兼容性最广。' },
        ]
      },
      {
        title: 'HSM 支持的 SSH CA',
        items: [
          { label: '密钥存储', text: '创建时选择本地或 HSM，然后选择提供商和一个未使用的签名密钥。CA 的密钥类型取自该密钥，私钥永远不会离开 HSM' },
          { label: '算法', text: 'RSA 和 ECDSA P-256、P-384 或 P-521 密钥。不提供 Ed25519 密钥：UCM 的 HSM 签名不覆盖 EdDSA，因此 Ed25519 SSH CA 使用软件密钥。也不提供 Brainpool 和 ML-DSA 密钥：UCM 可在 HSM 上用它们为 X.509 CA 签名，但 OpenSSH 证书没有对应的密钥类型' },
          { label: '一个密钥一个机构', text: '一个密钥只能用于一个认证机构，X.509 或 SSH。已被持有的密钥不会提供，指定它的请求会被拒绝 (409) 并给出持有它的 CA 的名称。只要 CA 存在，密钥及其提供商就无法删除' },
          { label: '权限', text: 'write:ssh_cas 和 read:hsm。没有 read:hsm 时 HSM 选项被禁用，拒绝 (403) 会指出缺少的权限' },
          { label: 'FIPS 与 HA', text: '在 FIPS 模式下，FIPS 模式拒绝的密钥不会提供。在 HA 模式下，位于 SoftHSM 或本地智能卡读卡器上的密钥会被拒绝 (409)，因为它只存在于一个节点' },
          { label: '令牌不可达', text: '创建 CA 时如果无法连接提供商 (503)，则不会创建任何内容：请在 HSM 页面中检查提供商后重试' },
        ]
      },
      {
        title: '服务器配置',
        items: [
          { label: 'Linux/macOS配置脚本', text: '下载一个POSIX shell脚本（.sh），自动配置sshd以信任此CA。快速安装：curl -sSL <url> | sudo bash' },
          { label: 'Windows配置脚本', text: '下载一个PowerShell脚本（.ps1），配置Windows OpenSSH Server（将CA密钥添加到sshd已信任的密钥中，在sshd_config顶部、任何Match块之外写入TrustedUserCAKeys或HostCertificate，用sshd -t和sshd -T检查结果，检查失败时还原之前的文件，重启sshd）。快速安装：iwr <url> | iex' },
          { label: '诊断信息块', text: '当Add-WindowsCapability失败时（WSUS / 已加入域），脚本会打印一个带标签的信息块，说明策略状态和三种补救路径，脚本本身绝不修改WSUS / WU策略' },
          { label: '试运行', text: '两个脚本都支持-DryRun / --dry-run参数，可在不应用更改的情况下预览' },
          { label: '手动配置', text: '复制CA公钥，在sshd_config中添加TrustedUserCAKeys（User CA）或HostCertificate（Host CA）。' },
        ]
      },
      {
        title: '密钥吊销',
        items: [
          { label: 'KRL (Key Revocation List)', text: '用于吊销单个证书的紧凑二进制格式。通过sshd_config中的RevokedKeys配置。' },
          { label: '下载KRL', text: '从CA详情面板下载当前的KRL文件。' },
        ]
      },
      {
        title: 'TTL格式',
        items: [
          { label: '带后缀的时长', text: '默认TTL和最大TTL接受24h、7d、365d，可用后缀为s、m、h、d、w、y' },
          { label: '纯数字', text: '纯数字按秒解释（例如3600 = 1小时）' },
          { label: '验证', text: '格式错误的值会被拒绝，错误信息中会列出可接受的格式' },
        ]
      },
      {
        title: '允许的 Principal',
        items: [
          { label: '允许的 Principal', text: '以逗号分隔的模式（例如 deploy、team-*）。请求中的每个 principal 都必须匹配其中之一。' },
          { label: '允许任意主体', text: '列表为空的 CA 只有在勾选此选项时才会为任意名称签发，包括 root；否则不会签发任何证书。' },
          { label: '升级', text: '2.245 之前创建且未设置列表的 CA 仍会为任意 principal 签发：升级时会为它们勾选此选项。' },
        ]
      },
      {
        title: 'Key ID',
        items: [
          { label: '由 CA 设置', text: 'sshd 会将 Key ID 记录为持有者的身份。默认情况下，CA 将每个证书命名为 principals@CA name，设置了其他 Key ID 的请求会被拒绝。' },
          { label: '允许请求者设置 Key ID', text: '勾选后，请求者可自行选择 Key ID，例如工单号或员工编号。' },
          { label: '升级', text: '自 2.249 起，现有 CA 的此选项同样默认关闭。' },
        ]
      },
    ],
    tips: [
      '用户证书和主机证书使用单独的CA：切勿混用。',
      '由于速度和安全性，Ed25519是新部署的推荐选择。',
      '下载配置脚本可轻松配置服务器：它会自动处理备份和验证。',
    ],
    warnings: [
      '只要仍有其签发的证书，CA 就无法删除：请先删除这些证书，并更新服务器信任设置。',
      '如果CA私钥被泄露，其签发的所有证书都必须视为不可信。',
    ],
  },
  helpGuides: {
    title: 'SSH证书颁发机构',
    content: `
## 概述

SSH证书颁发机构（CA）是SSH证书认证的基础。无需将单独的公钥分发到每台服务器，只需创建一个CA并配置服务器信任它。CA签发的任何证书都会被自动接受。

UCM支持OpenSSH证书格式（RFC 4253 + OpenSSH扩展），OpenSSH 5.4+原生支持：服务器和客户端无需安装额外软件。

## CA类型

### User CA
User CA签发用于**将用户认证到服务器**的证书。当服务器信任User CA时，持有该CA签发的有效证书的用户即可登录（取决于principal匹配）。

**服务器配置：**
\`\`\`
# /etc/ssh/sshd_config
TrustedUserCAKeys /etc/ssh/user_ca.pub
\`\`\`

### Host CA
Host CA签发用于**将服务器认证到客户端**的证书。当客户端信任Host CA时，可以验证所连接服务器的合法性：消除"Trust On First Use"（TOFU）警告。

**客户端配置：**
\`\`\`
# ~/.ssh/known_hosts
@cert-authority *.example.com ssh-ed25519 AAAA...
\`\`\`

## 创建CA

1. 点击**创建SSH CA**
2. 输入描述性名称（例如："Production User CA"）
3. 选择CA类型：**User**或**Host**
4. 选择密钥算法：
   - **Ed25519**: 推荐。快速、密钥小巧、现代安全性。
   - **ECDSA P-256/P-384/P-521**: 良好的兼容性和安全性。
   - **RSA 4096**: 最广泛的兼容性，密钥较大。
5. 可选设置最大有效期和默认扩展
6. 列出允许的 principal，或勾选**允许任意主体**
7. 点击**创建**

### 使用 HSM 密钥

SSH CA 可以把私钥保存在 HSM 提供商上。

1. 在**创建 SSH CA** 中，将**密钥存储**设为 **HSM**
2. 选择 **HSM 提供商**，再选择**现有 HSM 密钥**：只列出未使用的 RSA 和 ECDSA P-256/P-384/P-521 签名密钥
3. 点击**创建**。CA 的密钥类型取自该密钥，私钥永远不会离开令牌

须知：
- HSM 上的 SSH CA 使用 RSA 或 ECDSA P-256、P-384 或 P-521 密钥。不提供 Ed25519 密钥：UCM 的 HSM 签名不覆盖 EdDSA，因此 Ed25519 SSH CA 使用软件密钥。也不提供 Brainpool 和 ML-DSA 密钥：UCM 可在 HSM 上用它们为 X.509 CA 签名，但 OpenSSH 证书没有对应的密钥类型。
- 一个 HSM 密钥只能用于一个认证机构，X.509 或 SSH。已被某个 CA 持有的密钥会被拒绝并给出该 CA 的名称，只要 CA 存在，密钥及其提供商就无法删除。
- 需要 \`write:ssh_cas\` 和 \`read:hsm\`。没有 \`read:hsm\` 时 **HSM** 选项被禁用。
- 在 FIPS 模式下，FIPS 模式拒绝的密钥不会提供。在 HA 模式下，位于 SoftHSM 或本地智能卡读卡器上的密钥会被拒绝，因为它只存在于一个节点。
- 创建 CA 时如果无法连接提供商，则不会创建任何内容。
### 允许的 Principal

**允许的 Principal**字段限制 CA 可为哪些名称签发，格式为以逗号分隔的模式（\`deploy\`、\`team-*\`、\`web??.example.com\`）。请求中的每个 principal 都必须匹配其中之一。

列表为空的 CA 不会签发任何证书，除非勾选了**允许任意主体**：勾选后它会为任意名称签发，包括 \`root\`。2.245 之前创建且未设置列表的 CA 隐式地就是这种行为；升级时会为它们勾选此选项，因此它们可继续正常工作。

### Key ID

sshd 会将证书的 Key ID 记录为持有者的身份。CA 将其设置为 \`principals@CA name\`，并拒绝设置了其他 Key ID 的请求，除非勾选了**允许请求者设置 Key ID**。此选项对所有 CA 默认关闭，自 2.249 起现有 CA 也是如此。

### TTL格式

**默认TTL**和**最大TTL**字段接受人类可读的时长：

- 带后缀的值: \`24h\`、\`7d\`、\`365d\`（可用后缀：\`s\`、\`m\`、\`h\`、\`d\`、\`w\`、\`y\`）
- 纯数字: 按**秒**解释（例如\`3600\` = 1小时）

格式错误的值会被拒绝，错误信息中会列出可接受的格式。

> 💡 用户证书和主机证书使用单独的CA。切勿将一个CA用于两种用途。

## 服务器设置

### 自动配置脚本

UCM生成一个POSIX shell脚本，自动配置您的服务器：

1. 打开CA，然后打开其**快速安装**选项卡
2. 点击**下载 .sh (Linux/macOS)**
3. 将脚本传输到您的服务器
4. 运行：

\`\`\`bash
chmod +x setup-ssh-ca.sh
sudo ./setup-ssh-ca.sh
\`\`\`

该脚本：
- 将CA密钥添加到sshd已信任的密钥中，绝不替换已有密钥
- 在\`sshd_config\`顶部、任何\`Match\`块之外写入TrustedUserCAKeys（User CA）或HostCertificate（Host CA）
- 用\`sshd -t\`和\`sshd -T\`检查结果，检查失败时还原之前的文件并报错
- 重新加载sshd
- 支持\`--dry-run\`预览更改

### 手动设置

#### User CA
\`\`\`bash
# 将CA公钥添加到服务器信任的公钥中
echo "ssh-ed25519 AAAA... user-ca" | sudo tee -a /etc/ssh/user_ca.pub

# 放在 sshd_config 顶部：放在末尾可能落入某个 Match 块
sudo sed -i '1i TrustedUserCAKeys /etc/ssh/user_ca.pub' /etc/ssh/sshd_config

# 检查后重新加载sshd
sudo sshd -t && sudo systemctl reload sshd
\`\`\`

#### Host CA
\`\`\`bash
# 签名服务器的主机密钥
# 然后添加到sshd_config：
sudo sed -i '1i HostCertificate /etc/ssh/ssh_host_ed25519_key-cert.pub' /etc/ssh/sshd_config
sudo sshd -t && sudo systemctl reload sshd
\`\`\`

## 密钥吊销列表（KRL）

SSH CA支持Key Revocation List来使被泄露的证书失效：

1. 在SSH证书页面吊销证书：CA会立即在 \`/ssh/krl/<refid>\` 发布新的KRL，无需认证
2. 在每台服务器上，**快速安装**选项卡中的 **SSH代理** 命令会安装KRL并每15分钟拉取一次（参见SSH主机）
3. 或者从CA详情面板下载KRL并自行部署：

\`\`\`bash
# 添加到sshd_config
RevokedKeys /etc/ssh/revoked_keys
\`\`\`

> ⚠ 服务器必须配置为检查KRL。服务器获得新的KRL后吊销即生效：使用代理时最多15分钟。

## 最佳实践

| 实践 | 建议 |
|----------|---------------|
| 分离CA | 用户证书和主机证书使用不同的CA |
| 密钥算法 | 新部署使用Ed25519，旧版兼容使用RSA 4096 |
| CA有效期 | 保持CA长期有效；改用短期证书 |
| 备份 | 保留 UCM 备份：CA 私钥无法单独导出 |
| Principal映射 | 将principal映射到具体用户名，而非通配符 |
`
  }
}
