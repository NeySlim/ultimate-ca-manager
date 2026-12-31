export default {
  helpContent: {
    title: 'ACME 服务器',
    subtitle: '为 ACME 客户端签发证书',
    overview: 'UCM 是您网络中的 ACME 服务器（RFC 8555）：ACME 客户端获取由您的 CA 签名的证书，必要时可为每个域名指定 CA。来自外部机构的证书位于“公共证书”。',
    sections: [
      {
        title: '选项卡',
        items: [
          { label: '选项卡', text: '标题下方的状态行显示服务器是否响应、负责签名的 CA、可复制的目录 URL 以及最近一次操作。选项卡通往账户、订单、域名、EAB 凭据、设备、已签发的证书，最后是设置。地址会保留视图（?tab=）' },
          { label: '账户', text: '页面首先显示服务器账户：按状态筛选、联系人、创建于、状态和订单。账户打开其详情，含账户、订单和质询选项卡，以及停用账户…（不可撤销，RFC 8555 §7.3.6）和删除' },
        ]
      },
      {
        title: "Renewal Information (ARI, RFC 9773)",
        content: "本地 ACME 服务器公布 renewalInfo 资源，使客户端了解每个证书的理想续期时机。",
        items: [
          { label: "建议窗口", text: "返回一个以到期前为中心的开始/结束窗口，使续期错峰分布" },
          { label: "吊销", text: "已吊销证书返回过去的窗口 → 合规客户端立即续期" },
          { label: "无需认证", text: "renewalInfo 是普通 GET，无需账户或 JWS（RFC 9773）" },
          { label: "ACME 代理 (v2.252)", text: "对于通过代理签发的证书，会转发上游 CA 的窗口及其 Retry-After，最长缓存一小时。当 CA 未公布 renewalInfo、未给出可用的答复，或证书已在 UCM 中吊销时，窗口由本地计算" },
        ]
      },
      {
        title: '本地 ACME 服务器',
        items: [
          { label: '配置', text: '启用/禁用内置 ACME 服务器，选择默认 CA' },
          { label: '本地域名', text: '将内部域名映射到特定 CA 以实现多 CA 签发' },
          { label: '账户', text: '查看和管理已注册的 ACME 客户端账户' },
          { label: '账户邮箱 (v2.218)', text: '本地账户的联系邮箱可在其详情面板中编辑。根据 RFC 8555，联系信息归 ACME 客户端所有，因此客户端下一次更新账户时可能会覆盖该值' },
          { label: '历史', text: '跟踪所有 ACME 证书签发订单' },
                  { label: '本地订单 (v2.217)', text: '订单视图列出内置服务器的订单，支持状态过滤、单个删除和清理；过期未签发的订单每 6 小时自动清理，无配置文件的订单使用默认签名摘要。自 v2.218 起，清理还会移除已验证授权中残留的 pending 同级质询，自 v2.252 起还会移除已过期和已使用的 nonce' },
                  { label: '配置文件与模板 (v2.221)', text: '证书配置文件（draft-ietf-acme-profiles）在目录中公布，由客户端在每个订单中选择。每个配置文件设定有效期和摘要，并可绑定证书模板，绑定后模板的密钥用法和扩展密钥用法将决定签发的证书' },
                  { label: '默认配置文件', text: '大多数客户端不请求任何配置文件。在配置文件下方选择的默认配置文件会应用于这些订单；未设置时，它们获得 90 天有效期和默认摘要' },
                  { label: '吊销 (v2.248)', text: '客户端发送用于吊销的证书必须与存储的证书逐字节一致。只有 RSA 或 EC P-256、P-384、P-521 证书密钥可以自行签署请求：ML-DSA、EdDSA 或 Brainpool 证书请使用下单的账户吊销' },
          { label: '按授权吊销 (v2.252)', text: '持有此 ACME 服务器所签发证书的每个名称和 IP 地址的有效且未过期授权的账户，即使该证书由其他账户下单，也可以吊销它（RFC 8555 §7.6）。由自动批准授予的授权不计入' },
          { label: '自动批准的域名', text: '由自动批准授予的授权仅在其域名处于自动批准状态时有效。取消该选项或移除该域名后，客户端必须重新完成挑战' },
          { label: '请求的日期 (v2.252)', text: '订单可以请求 notBefore 和 notAfter（cert-manager 的 duration、lego 的 --not-after）：证书恰好带有这些日期。长于配置文件有效期、超出签发 CA 有效期、被策略禁止或已过去的窗口会被拒绝，而不是以其他日期签发' },
          { label: '到期 (v2.252)', text: '超过到期时间的订单，或其有效授权已过期的订单，无法再完成：它会变为 invalid，客户端需要重新下单。已过期的有效授权显示为 expired' },
          { label: '挑战 (v2.252)', text: '以空负载读取挑战绝不会启动其验证：客户端为此提交 {}。tls-alpn-01 证书必须恰好以被验证的名称或 IP 地址作为其主题备用名称' },
          { label: 'CAA 标识 (v2.252)', text: '目录将已配置的 CAA 标识符作为 caaIdentities 公布，否则使用公开的 ACME 主机，完成订单时用同一列表检查 CAA 记录' },
        ]
      },
      {
        title: 'EAB 凭据(服务器端)',
        content: '当 UCM 作为 ACME 服务器时,External Account Binding(RFC 8555 §7.3.4)允许在客户端注册账户之前要求预先发行的凭据:',
        items: [
          { label: '签发', text: '从 ACME → EAB 凭据 生成新的 kid + HMAC 密钥对' },
          { label: '分发', text: '将 kid + HMAC 交给客户端(cert-manager、certbot、acme.sh)' },
          { label: '绑定', text: '客户端在 newAccount 上对 MAC 密钥签名 JWS 以绑定其 ACME 账户' },
          { label: '撤销', text: '随时撤销 kid，现有账户继续工作，新绑定被拒绝。如需轮换，请创建新的 kid 并撤销旧的' },
          { label: '审计', text: '签发、轮换和撤销在执行操作员名下进行审计' },
          { label: '域名限制', text: '将凭据限制为其可申请的域名：*（任意）、*.example.com（所有子域名）或显式列表，空列表将完全阻止签发。在 new-order/new-authz 上强制执行，服务器和代理均适用；仅在要求 EAB 时有意义' },
          { label: '验证类型、配置文件和限额', text: '将凭据限制为某些验证类型（DV、OV、IV、EV，或“无类型”：没有 CA/Browser Forum 策略），类型取自 ACME 配置文件绑定的模板，否则取自 CA 的 CA/Browser Forum 模式，否则在 CA 自身带 CPS 的策略为保留 OID 时取自该策略，并限制为某些 ACME 配置文件；添加签发限额，例如每 10 分钟 10 张证书，适用于所有类型或某一类型。未允许的类型或配置文件会拒绝 new-order（unauthorized）；达到限额会拒绝 new-order 和 finalize（rateLimited，并带 Retry-After）。仅适用于内置 ACME 服务器' },
        ]
      },
      {
        title: '设备（Apple 证明）',
        content: 'Apple 设备可为其硬件保护的密钥获取证书：Apple 证明密钥属于哪台设备，UCM 仅向列表中的设备签发。该服务默认关闭，需在 ACME → 设备 中启用。',
        items: [
          { label: '设置', text: '签发 CA（不能是处于 CA/Browser Forum 模式的 CA）、决定有效期和模板的 ACME 配置文件，以及是否将序列号或 UDID 写入证书（默认不写入）' },
          { label: '列表', text: '每台设备一个条目：与设备显示完全一致、区分大小写的序列号或 UDID，以及其证书所含的名称和地址。可逐个添加或导入 CSV' },
          { label: '设备配置文件', text: 'Apple 有效负载使用选项卡中显示的设备目录 URL，并要求硬件绑定密钥和证明（HardwareBound 和 Attest 为 true）。设备目录不要求外部账户绑定，且只能订购设备证书' },
          { label: '签发内容', text: '证书包含经证明的密钥和条目中的名称。请求中的其他内容一概不采用；若请求了条目中没有的名称，则会被拒绝' },
          { label: '移除或停用', text: '新订单和未完成的订单会被拒绝。已签发的证书仍然有效：移除时会列出它们并提供吊销选项' },
          { label: '隐私', text: '对于证明，UCM 只保留密钥指纹和格式。订单中的序列号或 UDID 还会保留在订单及其授权中（未签发证书时约 7 天后删除，否则保留到订单或其账户被删除为止）、相应的审批请求中（如有），以及审计日志中，保留期限以该日志的设置为准（默认无限期），即使设备已从列表中移除' },
        ]
      },
      {
        title: '在内部 / 私有 IP 上的 ACME',
        content: 'HTTP-01 和 TLS-ALPN-01 验证对 RFC1918、loopback、.lan / .local / .corp 目标开箱即用，UCM 的主要部署模式。',
        items: [
          { label: '开关', text: '设置 → 允许私有和内部地址(默认:开启)' },
          { label: '开关', text: '公共证书，设置 → 允许回环 ACME CA，用于托管在 127.0.0.1 上的 CA（默认：关闭）；它同样适用于连接测试、CA 账号的创建和注册，以及设置中的目录 URL 和代理上游 URL' },
          { label: '始终阻止', text: '云元数据 IP(169.254.169.254、fd00:ec2::254 等)无条件阻止' },
        ]
      },
      {
        title: '多 CA 解析',
        content: '当 ACME 客户端请求证书时，UCM 按以下顺序解析签名 CA：',
        items: [
          '1. 本地域名映射：精确域名匹配，然后父域名',
          '2. DNS 域名映射：检查为 DNS 提供商配置的签发 CA',
          '3. 全局默认：ACME 服务器配置中设置的 CA',
          '4. 仅当以上步骤均未选定 CA 时：第一个能够签名（拥有私钥、在线、有效、未吊销）、在签发时可选且不受限制（CA/Browser Forum 模式、名称约束、不含服务器身份验证的扩展密钥用法）的中间 CA；如果没有，则为第一个能够签名的 CA，包括根 CA',
          '已选定的 CA（域名映射或默认值）若无法签名（已删除、无私钥、离线或已吊销），订单将被拒绝：不会改由其他 CA 签名',
        ]
      },
      {
        title: 'IP 地址证书 (RFC 8738)',
        content: '本地 ACME 服务器不仅可以为 DNS 名称签发证书，还可以为 IPv4 和 IPv6 地址签发证书。在订单中使用标识符类型“ip”。',
        items: [
          { label: '标识符', text: '使用 { "type": "ip", "value": "192.0.2.10" }（IPv4）或像 2001:db8::1 这样的 IPv6 字面量下单' },
          { label: '质询', text: '仅提供 HTTP-01 和 TLS-ALPN-01, 根据 RFC 8738，IP 标识符禁止使用 DNS-01' },
          { label: 'TLS-ALPN-01 SNI', text: '验证使用反向 DNS 形式（in-addr.arpa / ip6.arpa）作为 SNI 主机名' },
          { label: '签发的 SAN', text: '证书包含 iPAddress SAN；支持 DNS + IP 混合订单' },
          { label: '内部 IP', text: 'RFC1918 和环回地址开箱即可验证，UCM 的主要部署模式' },
        ]
      },
      {
        title: '持久 DNS 验证 (dns-persist-01)',
        content: '本地 ACME 服务器可通过绑定到 ACME 账户的持久 TXT 记录验证域名 (draft-ietf-acme-dns-persist)：续期时无需写入 DNS。可选启用，默认关闭。',
        items: [
          { label: '记录', text: '创建 _validation-persist.<domain> TXT "<issuer-domain>; accounturi=<account URL>"，challenge 对象会公布这两个期望值' },
          { label: '启用', text: '设置 → 持久 DNS 验证 (dns-persist-01)' },
          { label: '通配符 / 子域名', text: '追加 policy=wildcard 可同时授权通配符证书及已验证名称的子域名' },
          { label: 'persistUntil', text: '可选的 persistUntil=<unix timestamp> 会在该时间之后阻止新的验证' },
          { label: '安全', text: '只要记录存在，账户密钥即拥有签发能力，删除 TXT 记录即可撤销' },
        ]
      },
    ],
    tips: [
      'ACME 目录 URL：https://your-server:port/acme/directory',
      '当 UCM 是 ACME 服务器时，在 ACME → EAB 凭据 中签发您自己的 EAB 凭据',
      '对于 Kubernetes/cert-manager：参见 examples/kubernetes/cert-manager/ 中的参考清单',
      '使用本地域名为不同的内部域名分配不同的 CA',
      '签发 CA 必须能够签名：拥有私钥、在线且未吊销',
      '通配符域名 (*.example.com) 需要 DNS-01 验证',
    ],
    warnings: [
      '域名验证是必需的：您的服务器必须可达或已配置 DNS',
    ],
  },
  helpGuides: {
    title: 'ACME 服务器',
    content: `
## 概述

UCM 内置 ACME 服务器（Automated Certificate Management Environment，RFC 8555）：您网络中的 ACME 客户端获取由您的 CA 签名的证书。UCM 从外部机构获取的证书见**公共证书**一章。

## 本地 ACME 服务器

### 配置
- **启用/禁用**: 切换内置 ACME 服务器
- **默认 CA**: 选择默认签署证书的 CA
- **服务条款**: 可选的标题和 Markdown 文本，由 UCM 提供并从目录中链接

### ACME 目录 URL
\`\`\`
https://your-server:8443/acme/directory
\`\`\`

certbot、acme.sh 或 Caddy 等客户端使用此 URL 来发现 ACME 端点。

### 本地域名（多 CA）
将内部域名映射到特定 CA。这允许不同域名由不同 CA 签署。

1. 点击**添加域名**
2. 输入域名（例如 \`internal.corp\` 或 \`*.dev.local\`）
3. 选择**签发 CA**
4. 启用/禁用**自动批准**
5. 点击**保存**

### CA 解析顺序
当 ACME 客户端请求证书时，UCM 按以下顺序确定签名 CA：
1. **本地域名映射**: 精确匹配，然后父域名匹配
2. **DNS 域名映射**: 为 DNS 提供商配置的 CA
3. **全局默认**: ACME 服务器配置中设置的 CA
4. **第一个可用**: 仅当以上步骤均未选定 CA 时，第一个能够签名（拥有私钥、在线、有效、未吊销）、在签发时可选且不受限制（CA/Browser Forum 模式、名称约束、不含服务器身份验证的扩展密钥用法）的中间 CA；如果没有，则为第一个能够签名的 CA，包括根 CA

由域名映射或默认值选定的 CA 若无法签名（已删除、无私钥、离线或已吊销），订单将被拒绝：不会改由其他 CA 签名。

### EAB 凭据（服务器端）
当 UCM 作为 ACME 服务器（或代理）时，可以要求 **External Account Binding**：客户端必须出示预先签发的 kid + HMAC 密钥才能注册账户。在 **ACME → EAB 凭据** 中签发和撤销凭据。

每个凭据都可以限制为**其可申请证书的域名**：
- \`*\`: 任意域名（新建及既有凭据的默认值）
- \`*.example.com\`: 该域名及其所有子域名
- 显式域名列表
- **空列表将完全阻止**该凭据的签发

限制在 new-order 和 new-authz 上强制执行，内置 ACME 服务器和代理均适用。仅在**要求 EAB** 时才有意义：否则客户端无需凭据即可注册。

每个凭据还可以限制为某些**验证类型**（DV、OV、IV、EV，或用于没有 CA/Browser Forum 策略的证书的*无类型*），类型取自 ACME 配置文件绑定的模板，否则取自 CA 的 CA/Browser Forum 模式，否则在 CA 自身带 CPS 的策略为保留 OID 时取自该策略，并限制为某些 **ACME 配置文件**。**签发限额**统计在滑动时间窗口内（1 秒到 10 年）为绑定到该凭据的账户签发的证书，适用于所有类型或某一类型（例如每 10 分钟 10 张 DV、每 5 小时 5 张 OV）；所有限额同时生效。未允许的类型或配置文件会以 \`unauthorized\` 拒绝 new-order；达到限额会以 \`rateLimited\` 拒绝 new-order 和 finalize，并通过 Retry-After 说明订单何时可以成功。列表显示每个限额及其使用情况（\`10 分钟 内 3 / 10\`）。这些限额仅适用于内置 ACME 服务器。

### 设备（Apple 证明）
**ACME → 设备** 允许列表中的 Apple 设备为其硬件保护的密钥获取证书（IETF 草案 *device-attest-01*）。默认关闭。

1. 选择签发 CA；如果 90 天的客户端身份验证不合适，再选择一个 ACME 配置文件，然后启用服务
2. 添加设备：与设备显示完全一致、区分大小写的序列号或 UDID，以及其证书所含的名称
3. 将设备目录 URL 填入 MDM 的 ACME 证书有效负载，并使用 **Apple 配置文件的值**（**设置**） 中列出的值，同时在同一配置文件中加入 UCM 的 TLS 证书的根 CA

- 通过 User Enrollment 注册的设备，若其证明中既无序列号也无 UDID，则无法识别，会被拒绝
- 不在列表中的设备只有在其证明通过验证后才会得知；拒绝记录及其编号写入审计日志
- 同一设备的两张证书可以并存：互不吊销
- 移除或停用设备会拒绝其新订单和未完成的订单，但本身不会吊销任何证书

### 账户
查看已注册的 ACME 客户端账户：
- 账户 ID 和联系邮箱
- 注册日期
- 订单数量

### 历史
浏览通过 ACME 签发的证书：
- 通用名称
- 状态
- 签发者
- 到期日期
- 来源

### 请求的日期
订单可以携带 \`notBefore\` 和 \`notAfter\`（带 \`duration\` 的 cert-manager、lego 的 \`--not-after\`）。证书恰好以这些日期签发，否则请求会以 \`malformed\` 被拒绝：窗口长于配置文件的有效期（时钟偏差 15 分钟除外）、超出签发 CA 的有效期，或已经过去。长于策略最大有效期的窗口会在完成订单时以 \`malformed\` 拒绝，订单变为无效；超过密钥类型期限的窗口以 \`badCSR\` 拒绝，订单保持就绪，可用另一密钥的 CSR 再次完成。未指定时使用配置文件的有效期。

### 吊销
客户端使用其账户密钥或证书自身的密钥吊销，且发送的证书必须与存储的证书逐字节一致：仅凭序列号永远不够。持有此 ACME 服务器所签发证书的每个名称和 IP 地址的有效且未过期授权的账户，无论由谁下单，也可以吊销它；由自动批准授予的授权不计入。只有 RSA 或 EC P-256、P-384、P-521 密钥可以签署 ACME 请求，因此 ML-DSA、EdDSA 或 Brainpool 证书需使用下单的账户吊销；UCM 会在拒绝信息中说明这一点。由自动批准授予的授权仅在其域名处于自动批准状态时有效：取消该选项或移除该域名后，尚未完成的订单会变为无效。通过挑战证明的授权在到期前一直有效。证书等待审批时，请求会列出未证明控制权的名称。

## IP 地址证书 (RFC 8738)

本地 ACME 服务器不仅可以为 DNS 名称签发证书，还可以为 **IP 地址**（IPv4 和 IPv6）签发证书。适用于内部服务、设备以及直接通过 IP 寻址的主机。

### 订购 IP 证书
在 ACME 订单中使用标识符类型 \`ip\`：
\`\`\`json
{
  "identifiers": [
    { "type": "ip", "value": "192.0.2.10" },
    { "type": "ip", "value": "2001:db8::1" }
  ]
}
\`\`\`
也支持 DNS + IP 混合订单。

### 验证
- 对于 IP 标识符，仅提供 **HTTP-01** 和 **TLS-ALPN-01** 质询。根据 RFC 8738，IP **禁止使用 DNS-01**。
- **HTTP-01** 直接连接到 IP（IPv6 字面量需加方括号，例如 \`http://[2001:db8::1]/...\`）。
- **TLS-ALPN-01** 使用 IP 的反向 DNS 形式（\`in-addr.arpa\` / \`ip6.arpa\`）作为 SNI 主机名。

- **TLS-ALPN-01** 要求验证证书的 SubjectAltName 恰好只包含所验证的名称或 IP，不得有其他内容。

### 签发的证书
签名后的证书为每个已验证的 IP 包含一个 **iPAddress** SubjectAltName 条目。CSR 也可以将订单中的某个 IP 地址放入其公用名。

> 💡 内部地址（RFC1918、环回）开箱即可验证: UCM 的主要部署模式。云元数据 IP 仍被阻止。

## 持久 DNS 验证 (dns-persist-01)

本地 ACME 服务器支持 **dns-persist-01** (draft-ietf-acme-dns-persist)：通过绑定到 ACME 账户的**持久** TXT 记录进行验证：续期时无需写入 DNS。

### 设置
1. 在 **设置 → 持久 DNS 验证** 中启用（默认关闭）。
2. 只需创建一次记录：
\`\`\`
_validation-persist.app.example.com. IN TXT "ca.example.com; accounturi=https://ca.example.com/acme/acct/<id>"
\`\`\`
challenge 对象会公布期望的 \`accounturi\` 和 \`issuer-domain-names\`。

### 选项
- \`policy=wildcard\`: 同时授权通配符证书及已验证名称的子域名（父域名上的记录覆盖其子域名）
- \`persistUntil=<unix-timestamp>\`: 在该时间之后阻止新的验证

> ⚠️ 只要记录存在，ACME 账户密钥即拥有签发能力：删除 TXT 记录即可撤销。

## 使用 certbot

\`\`\`
# 注册账户（Let's Encrypt：默认）
certbot register --agree-tos --email admin@example.com

# 使用自定义 ACME CA + EAB 注册
certbot register \\
  --server 'https://acme.zerossl.com/v2/DV90' \\
  --eab-kid 'your-key-id' \\
  --eab-hmac-key 'your-hmac-key' \\
  --agree-tos --email admin@example.com

# 使用 ECDSA 密钥请求证书
certbot certonly --server https://your-server:8443/acme/directory \\
  --standalone -d myserver.internal.corp \\
  --key-type ecdsa --elliptic-curve secp256r1

# 续期
certbot renew --server https://your-server:8443/acme/directory
\`\`\`

## 使用 acme.sh

\`\`\`
# 默认（Let's Encrypt）
acme.sh --issue -d example.com --standalone

# 使用自定义 ACME CA + EAB 和 ECDSA
acme.sh --issue \\
  --server 'https://acme-v02.harica.gr/acme/TOKEN/directory' \\
  --eab-kid 'your-key-id' \\
  --eab-hmac-key 'your-hmac-key' \\
  --keylength ec-256 \\
  -d example.com --standalone
\`\`\`

> ⚠ 对于内部 ACME，客户端必须信任 UCM CA。在客户端的信任存储中安装根 CA 证书。

## 续期信息（ARI，RFC 9773）

本地 ACME 服务器在其 directory 中公布 \`renewalInfo\`，并为每个证书提供**建议续期窗口**。

- 窗口以到期前为中心 → 续期随时间错峰
- 已吊销证书 → 过去的窗口（立即续期）
- 对 \`/acme/renewalInfo/<certID>\` 的无认证 GET
- ACME 代理：对于通过代理签发的证书，会转发上游 CA 的窗口及其 Retry-After；当 CA 没有或未作答时，由本地计算

`
  }
}
