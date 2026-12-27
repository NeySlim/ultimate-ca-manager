export default {
  helpContent: {
    title: 'SCEP',
    subtitle: '简单证书注册协议',
    overview: 'SCEP 使网络设备（路由器、交换机、防火墙）和 MDM 解决方案能够自动请求和获取证书。设备使用质询密码进行认证。',
    sections: [
      {
        title: '选项卡',
        items: [
          { label: '配置文件', text: '页面首先显示配置文件，上方一行显示 SCEP 是否响应、默认配置的 CA 和地址以及最近一次操作。名称打开其详情，含启用或禁用、重新生成密码…（新值仅显示一次，关闭前请复制）、编辑和删除。尚未配置任何内容时，页面提供 SCEP 向导，而不显示空列表' },
          { label: '默认配置', text: '不含配置文件名称的地址 /scep/pkiclient.exe，由设置中选择的 CA 提供服务。其详情包含该 CA 的质询密码（显示、复制、重新生成）以及 Cisco IOS 示例' },
          { label: '请求', text: '待处理、已批准和已拒绝的 SCEP 注册请求，按状态筛选，由服务器搜索和分页；请求打开其详情，含批准和拒绝' },
          { label: 'Intune 应用注册', text: '由验证 Intune 质询的配置文件共享的 Entra 应用注册（租户 ID、客户端 ID、客户端密钥）；编辑时密钥留空则保留当前密钥，测试连接仅获取令牌并发现服务，不消耗任何质询，仍被配置文件使用的应用无法删除' },
          { label: '设置', text: '带保存栏的 SCEP 服务器设置表单：CA 选择、自动批准、质询密码有效期（超出服务器范围的值在保存前被拒绝）' },
        ]
      },
      {
        title: '配置',
        items: [
          { label: '签名 CA', text: '选择签署 SCEP 注册证书的 CA。设备会用此 CA 加密其请求，因此它必须在软件中持有 RSA 密钥：EC、HSM 支持、无密钥、离线和已吊销的 CA 不会列出 (v2.248)' },
          { label: '自动批准', text: '自动批准带有有效质询密码的请求，或由同一端点签发的证书所签署的续期请求。自动批准需要挑战密码，或配置文件上的 Intune 验证：没有它们时所有新的注册都会被拒绝，因此不会保存；此前这样保存的配置文件或设置会显示“注册被拒绝”' },
          { label: '通过纯 HTTP 提供', text: '默认关闭。同时在 HTTP 协议端口（默认 8080）上应答 SCEP，地址为 http://your-server:8080/scep/pkiclient.exe 和各配置文件 URL，供 sscep 等无法使用 HTTPS 的客户端使用。RFC 8894 §7.10：SCEP 消息本身已受保护，CMS 信封使质询密码保持私密' },
          { label: '质询密码', text: '设备用于认证注册的共享密钥。由同一端点（配置文件或全局）签发的证书所签署的续期请求（RenewalReq）由该证书认证，因此不检查其质询，更换密钥也不会阻止已注册的设备续期（RFC 8894 §2.4）。任何其他证书仍需要该端点的质询' },
          { label: '设备密钥 (v2.248)', text: '设备使用 RSA、ECDSA、Ed25519 或 ML-DSA 密钥签署其请求；ML-DSA 签名遵循 RFC 9882（SHA-512 摘要）。Ed448 会被拒绝，FIPS 模块不批准 ML-DSA 时，FIPS 模式下 ML-DSA 也会被拒绝' },
          { label: '请求名称', text: '主题或 DNS 名称违反 RFC 5280 的请求（CN 超过 64 个字符，或 DNS 名称含空格、撇号或下划线，例如 iOS 设备名称）会在验证其质询之后、入队之前被拒绝并说明原因，同时通知 Intune 该拒绝；续期会沿用其证书所带的名称。请用符合 DNS 规范的值构建 Intune SAN DNS' },
        ]
      },
      {
        title: '配置文件',
        items: [
          { label: 'URL 片段', text: '每个配置文件通过 /scep/<segment>/pkiclient.exe 提供，将每个设备群或 MDM 配置指向其专属 URL' },
          { label: '证书模板', text: '绑定模板后，其密钥用法（KU/EKU）和有效期将决定通过该配置文件签发的每个证书' },
          { label: '签名摘要 (v2.251)', text: '通过配置文件签发的证书使用其模板的摘要签名，并提升到与 CA 密钥对应的摘要，这是策略可以覆盖的偏好。没有模板时，使用 CA 密钥的摘要' },
          { label: '按配置文件的质询', text: '每个配置文件都有自己的质询密码，加密存储，过期窗口与全局质询相同' },
          { label: '默认端点', text: '不带片段的 /scep/pkiclient.exe 端点继续使用全局配置' },
          { label: 'Microsoft Intune 验证', text: '配置文件可以针对 Intune 自己的按设备 SCEP 质询进行验证，而不使用静态密码：在配置文件中从 Intune 应用注册选项卡选择一个应用注册（SCEP challenge validation 和 Application.Read.All 权限），自动批准仍为必需；升级时，每个现有配置文件会自动获得一个以其命名的应用，按租户和客户端去重' },
          { label: '手动审批', text: '通过配置文件提交的请求会以该配置文件的模板（有效期、密钥用法）批准，与自动批准签发的结果完全一致。批准前，详情会显示将要签发的全部内容；UCM 不会签发其他内容' },
          { label: '注册者不得持有的用途', text: '绑定到配置文件的模板不能包含 OCSP 签名、时间戳、任意用途或智能卡登录，SCEP 续期也绝不会沿用这些用途；当配置文件针对 Intune 验证时允许智能卡登录，因为 Intune 为身份作担保' },
          { label: 'RA 证书', text: '默认关闭。开启后，配置文件拥有自己的注册机构证书，在保存配置文件时由其 CA 签发：RSA-3072，digitalSignature 和 keyEncipherment，Certificate Request Agent EKU，有效期 365 天，在到期前 30 天以新密钥替换。GetCACert 连同直至根的 CA 链一起返回它，客户端为它加密请求，并由它签名响应。当 Intune 配置文件指定根 CA 时，Windows 需要它；Apple 设备尚未经过测试。“续订 RA 证书”会立即替换它，上一个证书在到期前仍可解密；再次续订会吊销更早的那个。其私钥永不导出，也不用于其他用途。在高可用模式下，所有节点运行 3.7 后才能开启' },
          { label: 'SCEP 向导', text: 'SCEP 向导（位于配置文件列表顶部）分步接入 Microsoft Intune、其他 MDM 或网络设备：Intune 的 Entra 应用注册（先创建，再测试），配置文件（其 CA、模板和挑战密码，可生成或自行输入），然后是需填写的值：每个平台的 URL（Windows 不带 /pkiclient.exe）、Root Certificate 及其 SHA-1 指纹、模板的密钥用法和有效期、可下载为 .cer 的受信任证书，以及设备的 Cisco IOS 片段。每一步的按钮会说明它保存什么：关闭会保留已保存的内容，只要页面保持打开，下次打开时即可继续。配置文件详情中的“需填写的值”可再次显示它们' },
        ]
      },
    ],
    tips: [
      '为每个 CA 使用唯一的质询密码以提高安全审计能力',
      '自动批准很方便，但在高安全环境中建议手动审核请求',
      'SCEP URL：https://your-server:8443/scep/pkiclient.exe 用于已配置的 CA，https://your-server:8443/scep/<profile>/pkiclient.exe 用于配置文件',
      'Intune 配置文件需要启用自动批准：Intune 的注册是同步的验证并签发往返过程，Intune 一侧没有批准队列',
    ],
    warnings: [
      '质询密码位于 CSR 中，CSR 在加密到 CA 的 CMS 信封内传输（RFC 8894 §2.4），因此纯 HTTP 不会暴露它；如果客户端把它作为信封外的签名属性发送，则会在 HTTP 上以及任何记录该请求的环节暴露',
    ],
  },
  helpGuides: {
    title: 'SCEP 服务器',
    content: `
## 概述

简单证书注册协议（SCEP）允许网络设备和移动设备管理（MDM）解决方案自动注册证书。它广泛支持路由器、交换机、防火墙和移动设备平台。

## 选项卡

### 请求
查看和管理 SCEP 注册请求：
- **待处理**: 等待审批的请求
- **已批准**: 已批准并已签发证书的请求
- **已拒绝**: 已拒绝的请求

请求的详情列出其申请的所有名称；若有策略暂留该请求，还会显示该策略及其涵盖的名称。

### 配置
配置 SCEP 服务器设置：
- **启用/禁用**: 开启或关闭 SCEP 服务
- **签名 CA**: 选择签署 SCEP 注册证书的 CA。设备会用此 CA 加密其请求，因此它必须在软件中持有 RSA 密钥：EC、HSM 支持、无密钥、离线和已吊销的 CA 不会列出 (v2.248)
- **自动批准**: 自动批准带有有效质询密码的请求，或由同一端点签发的证书所签署的续期请求。自动批准需要挑战密码，或配置文件上的 Intune 验证：没有它们时所有新的注册都会被拒绝，因此不会保存；此前这样保存的配置文件或设置会显示“注册被拒绝”
- **通过纯 HTTP 提供**: 默认关闭。同时在 HTTP 协议端口（默认 8080）上应答 SCEP，供 sscep 等无法使用 HTTPS 的客户端使用。RFC 8894 §7.10：SCEP 消息本身已受保护，因此不要求 TLS；CMS 信封使质询密码保持私密

### 配置文件
命名注册端点，每个都通过自己的 URL 提供服务：

\`\`\`
https://your-server:8443/scep/<profile>/pkiclient.exe
\`\`\`

每个配置文件绑定：
- **自己的 CA**: 不同的设备群可针对不同的 CA 注册
- **可选的证书模板**: 绑定后，模板的密钥用法、扩展密钥用法和有效期将决定通过该配置文件签发的每个证书
- **注册者不得持有的用途**: 绑定到配置文件的模板不能包含 OCSP 签名、时间戳、任意用途或智能卡登录，SCEP 续期也绝不会沿用这些用途；当配置文件针对 Intune 验证时允许智能卡登录，因为 Intune 为身份作担保
- **按配置文件的质询密码**: 加密存储，过期窗口与全局质询相同（或 Microsoft Intune 验证，见下文）
- **审批策略**: 每个配置文件可自动批准或手动审核

将每个设备群、MDM 配置文件或租户指向其专属配置文件 URL。不带片段的 \`/scep/pkiclient.exe\` 端点继续使用全局配置，保持不变。

### RA 证书
默认关闭。开启后，配置文件获得自己的注册机构 (RA) 证书，在保存配置文件时由其 CA 签发：RSA-3072 密钥，digitalSignature 和 keyEncipherment，Certificate Request Agent EKU (1.3.6.1.4.1.311.20.2.1)，有效期 365 天。此后 GetCACert 返回 RA 证书及直至根的 CA 链，客户端为 RA 加密请求，并由 RA 签名响应。

- **何时开启**：Windows，当 Intune SCEP 配置文件将根 CA 指定为 Root Certificate 时。Apple 设备尚未经过测试：请让它们继续使用不带 RA 的配置文件
- **续订**：在到期前 30 天、CA 证书变更或被吊销时以新密钥替换；配置文件详情中的 **续订 RA 证书** 会立即替换它。上一个 RA 在到期前仍可解密，因此待处理的请求或刚读取过 GetCACert 的客户端仍能完成注册。在上一个 RA 到期前再次续订会立即吊销它（superseded）：只有当前 RA 和上一个 RA 可以解密。续订后旧 RA 仍可解密：如果怀疑其密钥泄露，请同时吊销旧的 RA 证书（keyCompromise），此后它不再解密任何内容
- **密钥留在 UCM 中**：带密钥导出、密钥恢复、部署密钥、HTTPS、ACME 公共 vhost、SAML SP 证书、mTLS 登录以及重用该密钥的 ACME 客户端订单都会拒绝它；它不会作为 OCSP 响应者或 TSA 签名者的候选，并且只能从配置文件续订，不能原地续订。只能导出证书本身
- **高可用**：所有节点运行 3.7 后才能开启
- **CA/Browser Forum 模式**：RA 证书不是 Baseline Requirements 的证书配置 (BR 7.1.2)，因此不能在其 CA 处于该模式的配置文件上开启，预检会指出已开启它的配置文件；不带 RA 的 SCEP 继续服务

### 质询密码
配置文件的质询密码在其详情中；默认配置的质询密码按 CA 保存，位于**默认配置**的详情中，以及**设置**中其 CA 的下方。设备必须在其注册请求中包含有效的质询密码才能通过认证。

- **查看密码**: 显示默认配置的当前质询
- **重新生成**: 创建新的质询密码（对新的注册使旧密码失效）

由同一端点（配置文件或全局）签发的证书所签署的续期请求（RenewalReq）由该证书认证：不检查其质询密码，因此重新生成的密钥不会阻止已注册的设备续期（RFC 8894 §2.4）。在其他地方签发的证书（由其他配置文件、ACME、EST 或界面签发）仍需要该端点的质询。EC 设备仍会发送密码，用于对其应答加密。

## SCEP 注册流程

1. 设备发送 **GetCACert** 请求以获取 CA 证书
2. 设备生成密钥对并创建 CSR
3. 设备将 CSR 与**质询密码**一起封装，并发送 **PKCSReq**
4. UCM 验证质询密码
5. 如果启用自动批准，UCM 签署并返回证书
6. 如果未启用自动批准，由管理员审核并批准或拒绝

### 设备密钥
设备使用自己的密钥（RSA、ECDSA、Ed25519 或 ML-DSA）签署 PKCSReq。ML-DSA 签名按 RFC 9882 校验（SHA-512 摘要、密钥自身的算法标识符、无参数）。Ed448 签名会被拒绝，FIPS 模块不批准 ML-DSA 时，FIPS 模式下 ML-DSA 签名也会被拒绝。请求仍会加密到 RSA 签名 CA。

## SCEP URL

\`\`\`
https://your-server:8443/scep/pkiclient.exe            (已配置的 CA)
https://your-server:8443/scep/<profile>/pkiclient.exe  (按配置文件端点)
https://your-server:8443/cgi-bin/pkiclient.exe         (已配置的 CA，旧路径)
http://your-server:8080/scep/pkiclient.exe             (启用通过纯 HTTP 提供时)
\`\`\`

设备需要完整 URL 才能注册；单独的 \`/scep\` 是 Web 界面，而不是 SCEP 端点。使用配置文件 URL 可指向该配置文件的 CA、模板和质询密码。

### CA 轮换（GetNextCACert）
GetNextCACert 提供该端点 CA 的后继者，由当前 CA 签署：与其具有相同父 CA 和相同主题 DN、未被吊销、未脱机、持有软件 RSA 密钥且到期更晚的另一个 CA。仅显示名称相同的 CA 绝不会被提供；没有后继者时应答 404。

## 批准/拒绝请求

对于待处理的请求（已禁用自动批准）：
1. 查看请求详情（主题、事务 ID、状态、CSR）
2. 点击**批准**以签署并签发证书
3. 或点击**拒绝**并填写原因

通过配置文件提交的请求会以该配置文件的模板（有效期、密钥用法）签发，与自动批准的结果完全一致。

> 质询密码位于 CSR 中，而 CSR 在加密到 CA 的 CMS 信封内传输（RFC 8894 §2.4），因此纯 HTTP 不会暴露它。若客户端把它作为信封之外的已签名属性发送，则会暴露：请让这类客户端使用 HTTPS。

## 设备集成

### Cisco IOS
\`\`\`
crypto pki trustpoint UCM
  enrollment url https://your-server:8443/scep/pkiclient.exe
  password <challenge-password>
\`\`\`

### JAMF
在 SCEP 配置文件中配置：
- 服务器 URL：\`https://your-server:8443/scep/pkiclient.exe\`，或某个配置文件的 \`/scep/<profile>/pkiclient.exe\`
- 质询：来自 UCM 的密码

### Microsoft Intune
Intune 不支持静态质询密码：它会为每台设备签发自己的加密质询，只有 Intune 的 API 才能验证。在 SCEP **配置文件**（而非全局端点）上启用 **Microsoft Intune SCEP 质询验证**，并提供 Entra 应用注册的租户 ID、客户端 ID 和客户端密钥：

1. 在 Microsoft Entra ID 中注册一个应用，并授予其 **Intune API → SCEP challenge validation**（\`scep_challenge_provider\`）和 **Microsoft Graph → Application.Read.All** 应用程序权限，两者均需管理员同意
2. 在 **Intune 应用注册** 中添加一次应用注册（名称、租户 ID、客户端 ID、客户端密钥），然后点击**测试连接**，确认 UCM 能够连接到 Intune；随后在配置文件的 **应用注册** 选择器中选择它。同一租户的配置文件共享该应用注册，因此密钥只需在一处轮换
3. 在 Intune 中，将设备 SCEP 配置文件的服务器 URL 指向此配置文件的 \`/scep/<segment>/pkiclient.exe\` 端点

启用了 Intune 的配置文件必须启用**自动批准**。Intune 的注册是同步的验证并签发往返过程，Intune 一侧没有供人工审核的队列。

### SCEP 向导
位于配置文件列表顶部的 **SCEP 向导** 在一个对话框中完成这些操作：客户端（Windows 或 iOS/iPadOS 的 Intune、其他 MDM、网络设备），Intune 的 Entra 应用注册（先创建，再按其 ID 测试），带有 CA、模板和挑战密码的配置文件，然后是一页需填写的值。Intune 会得到每个平台的 SCEP 服务器 URL（Windows 不带 \`/pkiclient.exe\`，由其客户端追加）、Root Certificate 及其 SHA-1 指纹、模板的密钥用法和有效期，以及需先部署的受信任证书，每个都可下载为 DER 格式的 \`.cer\`；MDM 或设备会得到 URL、挑战密码、CA 的指纹，设备还会得到 Cisco IOS 片段。该页上的公共地址不会保存。配置文件详情中的 **需填写的值** 可打开现有配置文件的这一页。
`
  }
}
