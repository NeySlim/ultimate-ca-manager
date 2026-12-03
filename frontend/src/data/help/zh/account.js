export default {
  helpContent: {
    title: '我的账户',
    subtitle: '个人设置与安全',
    overview: '管理您的个人资料、安全设置和 API 密钥。启用双因素认证并注册安全密钥以增强账户保护。',
    sections: [
      {
        title: '个人资料',
        items: [
          { label: '姓名', text: '在整个应用中显示的名称' },
          { label: '电子邮件', text: '用于通知和账户恢复' },
          { label: '账户信息', text: '创建日期、最后登录时间、总登录次数' },
        ]
      },
      {
        title: '安全',
        items: [
          { label: '密码', text: '更改当前密码' },
          { label: '2FA (TOTP)', text: '通过身份验证器应用启用基于时间的一次性密码。已启用时再次启用会被拒绝：请先禁用' },
          { label: '安全密钥', text: '注册 WebAuthn/FIDO2 密钥（YubiKey、指纹识别等）' },
          { label: 'mTLS', text: '管理用于双向 TLS 认证的客户端证书' },
          { label: '强制修改密码 (v2.245)', text: '被要求设置新密码的账户（例如使用默认 changeme123 的首次启动管理员）在修改之前不能执行其他任何操作，包括 API 和 WebSocket；提示中提供“注销”而不是“跳过”。通过 INITIAL_ADMIN_PASSWORD 设置的密码无需修改' },
        ]
      },
      {
        title: 'API 密钥',
        items: [
          { label: '创建密钥', text: '生成新的 API 密钥，可设置在若干天后过期' },
          { label: '权限', text: '密钥带有创建时选择的范围，绝不超出您自己的权限。密钥只能创建或重新生成其自身持有权限的密钥' },
          { label: '吊销', text: '立即使 API 密钥失效' },
          { label: '已停用用户', text: '属于已停用用户的 API 密钥会被拒绝，即使密钥本身仍然有效' },
          { label: '仅限交互式会话', text: 'API 密钥（即使是完全访问密钥）无法更改您的个人资料、密码、2FA、安全密钥、mTLS 证书或会话，也无法通过用户管理操作访问您自己的账户：请以交互方式登录' },
        ]
      },
      {
        title: '偏好设置(服务器端同步)',
        content: '您的语言、主题家族和主题模式持久化在数据库中,并跨浏览器和设备跟随您:',
        items: [
          { label: '存储', text: '在 users.preferences(JSON)中。新端点 GET/PUT /api/v2/account/preferences' },
          { label: '自动应用', text: '/api/v2/auth/verify 返回您的偏好,并在每次页面加载时应用' },
          { label: '新浏览器', text: '从新设备登录或清除站点数据后 → 您选择的语言和主题被恢复' },
        ]
      },

    ],
    tips: [
      '管理员账户至少启用一种第二因素认证（TOTP 或安全密钥）',
      'API 密钥可设置在若干天后过期，适用于短期集成',
      'API 密钥也可以创建为永不过期，以用于长期运行的自动化',
      '使用任意 TOTP 应用扫描二维码：Google Authenticator、Authy、1Password 等',
      '主要列表页（证书、CA、模板、审计、策略、信任库等）上的过滤器选择会在重新加载之间持久化；CSR、审批、密钥恢复、发现和系统日志则从未过滤状态开始',
    ],
  },
  helpGuides: {
    title: '我的账户',
    content: `
## 概述

管理您的个人资料、安全设置和 API 密钥。

## 个人资料

- **姓名**: 在 UCM 中显示的名称
- **电子邮件**: 用于通知和密码恢复
- **账户信息**: 创建日期、最后登录时间、总登录次数

## 安全

### 修改密码
更改当前密码。必须符合系统密码策略（最小长度、复杂性要求）。

当 UCM 在登录时要求设置新密码（例如首次启动的 \`admin\` 账户），必须先完成修改：在修改完成之前，服务器会拒绝该会话的所有其他请求，包括 API 请求。

### 双因素认证（TOTP）
使用任意身份验证器应用添加基于时间的一次性密码：

1. 点击**启用 2FA**
2. 使用身份验证器应用扫描二维码（Google Authenticator、Authy、1Password 等）
3. 输入 6 位验证码进行确认
4. 保存**备份码**：仅显示一次

> ⚠ 如果您无法访问身份验证器和备份码，管理员必须为您禁用 2FA。

要将 2FA 迁移到新的身份验证器，请先禁用它：已启用时再次启用会被拒绝。

### 安全密钥（WebAuthn/FIDO2）
注册硬件安全密钥或生物认证器：
- YubiKey
- 指纹识别器
- Windows Hello
- Touch ID

1. 点击**添加密钥**
2. 输入密钥名称
3. 按照浏览器提示进行身份验证
4. 密钥将出现在已注册凭据列表中

启用或强制 2FA 时，已注册的密钥也可以完成密码登录的第二步：选择 **改用安全密钥**。

如果不使用验证器应用，请在双因素认证部分启用 **安全密钥作为第二因素**：此后每次密码登录都会要求您的一个密钥，并且在启用期间无法删除最后一个密钥。

### mTLS 证书
管理用于双向 TLS 认证的客户端证书：
- 上传客户端证书
- 下载已注册的证书
- 删除旧证书

## API 密钥

### 创建 API 密钥
1. 点击**创建密钥**
2. 输入**名称**（描述性名称，如"CI/CD 流水线"）
3. 可选设置**天数**形式的有效期
4. 点击**创建**
5. 立即复制密钥:, 仅显示一次

### 使用 API 密钥
在 \`X-API-Key\` 请求头中包含密钥：

\`\`\`
X-API-Key: <your-api-key>
\`\`\`

也可以作为 Bearer 令牌发送：\`Authorization: Bearer <your-api-key>\`

### 权限
每个密钥带有创建时选择的范围（**完全访问**、**只读**、**读写**、**仅证书**），绝不超出您账户的访问权限。**仅证书** 可签发 X.509 和 SSH 证书，并读取 CA、SSH CA 和 CRL，但不能创建或更改 CA。密钥只能创建或重新生成其自身持有权限的密钥。

API 密钥（即使是完全访问密钥）无法更改您的个人资料、密码、2FA、安全密钥、mTLS 证书或会话，也无法通过用户管理操作访问您自己的账户：这些操作需要交互式会话。

A key reads or changes another key of your account only with **write:apikeys** (**read:apikeys** to list or read one), and always reads, renames, regenerates and revokes itself. A key never deletes a key, it only revokes: the second Delete needs an interactive session. Your profile, preferences, sessions, security keys and mTLS certificates are read in an interactive session only.

### 吊销密钥
第一次点击**删除**会立即吊销 API 密钥：此后使用该密钥的请求会被拒绝。对已吊销的密钥再次点击删除则会将其移除。

> 💡 为 CI/CD 和自动化使用短期 API 密钥。
`
  }
}
