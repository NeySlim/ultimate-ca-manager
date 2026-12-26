export default {
  helpContent: {
    title: '证书模板',
    subtitle: '可复用的证书配置文件',
    overview: '定义预配置主题字段、密钥用途、扩展密钥用途、有效期和其他扩展的可复用证书配置文件。在签发或签署证书时应用模板。',
    sections: [
      {
        title: '来源',
        definitions: [
          { term: '系统', description: '安装时预置。复制一份即可获得可编辑的副本：其本身无法编辑或删除' },
          { term: '自定义', description: '在此创建或导入，也是唯一可以编辑和删除的类型' },
        ]
      },
      {
        title: '功能',
        items: [
          { label: '类型', text: 'Web Server、Email、VPN Server 或 Client、Code Signing、Client Auth、OCSP Signing、Smartcard Logon 或自定义。决定密钥用途、扩展密钥用途和 SAN 的默认值' },
          { label: '主题默认值', text: '预填组织、OU、国家、省/州、城市和 Email。Email 也会成为 SAN，无论证书类型如何' },
          { label: '密钥用途', text: '数字签名、密钥加密等' },
          { label: '扩展密钥用途', text: '服务器已知的任何用途：服务器认证、客户端认证、代码签名、邮件保护、智能卡登录、时间戳、OCSP 签名、IPsec、Microsoft RDP 等' },
          { label: 'SAN 类型', text: '使用此模板的请求可包含的名称类型（DNS、IP、Email、URI、UPN）。启用「强制执行允许的 SAN 类型」后，签发表单、CSR 签名、各注册协议、续期和审批会拒绝其他类型，仅由 CN 推导出的名称会被省略。新模板默认启用；之前的模板和内置模板默认关闭。未勾选任何项：允许所有类型' },
          { label: '有效期', text: '默认有效期，以秒、分钟、小时、天或年为单位（默认以天为单位）；短于一天的模板在列表中以小时显示' },
          { label: '复制', text: '克隆现有模板并进行修改' },
          { label: '来源筛选', text: '在工具栏中选择“自定义”即可隐藏内置模板，只处理您自己的模板。每个浏览器单独记住此选择' },
          { label: '停用', text: '已停用的模板（包括内置模板）不会出现在签发证书表单中，也不会提供给 Windows 自动注册，并显示「非活跃」徽章。点击「激活」即可恢复。内置模板可以停用，但不能编辑：请复制一份来修改' },
          { label: '导入/导出', text: '在 UCM 实例之间以 JSON 文件共享模板：页面一次导出一个模板，导入文件可包含一个或多个模板' },
          { label: 'qcStatements', text: '可选的 ETSI EN 319 412-5 声明，添加到使用该模板签发的每个证书：QcCompliance、QcType（签名、印章或网站）、QcSSCD、QcPDS（HTTPS URL 和两位语言代码）、QcRetentionPeriod、QcLimitValue、QcCClegislation（用于依据欧盟以外法律框架认定的合格证书）以及语义标识符。WSTEP 应用其匹配到的模板中的声明；EST 和 mTLS 不使用模板签发，CSR 中的 qcStatements 扩展会被忽略。不支持 QcIdentMethod、QcQSCDlegislation 和 PSD2 声明' },
          { label: '策略 OID', text: '额外的证书策略 OID（例如 ETSI QCP-n、QCP-l、QCP-n-qscd、QCP-l-qscd 和 QCP-w 策略），添加在 CA 自身策略之后，WSTEP 签发也包括在内；CA/Browser Forum 验证类型则排在最前' },
          { label: '验证类型（CA/Browser Forum）', text: '无、DV、OV、IV 或 EV：在策略 OID 中设置 CA/Browser Forum 的保留策略 OID（DV 2.23.140.1.2.1、OV 2.23.140.1.2.2、IV 2.23.140.1.2.3、EV 2.23.140.1.1），并移除其余三个。该 OID 声明符合 CA/Browser Forum 的要求；UCM 只添加您声明的内容，不做检查（合规性检查的 CA/Browser Forum 配置可检查已签发的证书）。一个模板最多包含一个：两个会被拒绝，与其并列的 anyPolicy 也会被拒绝。签发时该 OID 排在最前；当 CA 自身策略为 anyPolicy（默认）时，其 CPS URI 移到该 OID 上，且不再包含 anyPolicy。证书详情显示从证书本身读取的类型，ACME 配置显示其模板的类型。如果 CA 证书列出了自己的策略，却既没有 anyPolicy 也没有该 OID，则策略验证不会接受该 OID（RFC 5280 §6.1.3）' },
          { label: '自定义扩展', text: 'UCM 未建模的扩展，每项包含一个 OID、关键标志和十六进制的 DER 值，按原样添加到使用该模板签发的每个证书 (签发表单、签署 CSR、ACME、SCEP、WSTEP、审批; 续期时保留)。签发表单可以添加更多扩展，或替换 OID 相同的扩展。UCM 自身设置的扩展会被拒绝: 请使用它们各自的设置。不识别关键扩展的客户端会拒绝该证书' },
          { label: '密钥类型', text: 'RSA-2048、RSA-3072、RSA-4096、EC-P256、EC-P384 或 EC-P521，搭配 SHA-256、SHA-384 或 SHA-512 摘要，或 ML-DSA-44、ML-DSA-65 或 ML-DSA-87。摘要是签发 CA 的签名哈希，而非叶子密钥的哈希：它仍适用于 RSA 或 EC CA 下的 ML-DSA 叶子证书，而 ML-DSA CA 会忽略它' },
          { label: '摘要偏好 (v2.251)', text: '所有基于该模板签发的路径（签发表单、签署 CSR、ACME、SCEP、WSTEP、TSA 签名者；EST 不使用模板）都使用其摘要签名，并提升到与 CA 密钥对应的摘要：P-384 为 SHA-384，P-521 为 SHA-512。策略禁止时，改用所允许的最接近的更强摘要，结果会显示“Signature digest X replaced by Y by policy”' },
          { label: 'Brainpool', text: 'EC-BP256、EC-BP384 和 EC-BP512（RFC 5639，在密钥类型列表中归入 Brainpool 分组，FIPS 模式下隐藏）。OpenSSL 和 Windows 可以读取其证书链和签名，但 Chrome、Firefox、Go、rustls、GnuTLS 以及未使用 Bouncy Castle 的 Java 在 TLS 中会拒绝它们，Windows Schannel 默认也未启用。在 HSM 上，只有 PKCS#11 提供者可以存放这些密钥' },
        ]
      },
      {
        title: 'Windows 自动注册',
        items: [
          { label: '允许自动注册', text: '在证书注册策略中将模板通告为 autoEnroll=true，使 GPO/Kerberos 客户端在登录时自动请求它。默认关闭，没有它仍可手动注册' },
          { label: '从 Active Directory 构建主题', text: '从请求者的 AD 对象（通过 AD 连接器）派生主题和 SAN，而不要求客户端提供，用于无人值守的 GPO 自动注册。在 Kerberos 端点上，请求中指明的主题会被忽略，计算机账户会被拒绝；机器模板始终取计算机的 DNS 名称' },
          { label: '将注册限制为 AD 组', text: '只有配置的 AD 组成员（包括嵌套成员）才能通过 Kerberos 端点注册。留空 = 任何已认证的主体。用户名/密码端点不强制执行' },
          { label: '固定主题字段', text: '将 C/ST/L/O/OU 值强制应用于通过 WSTEP 签发的每个证书，覆盖 CSR 或 AD 派生的这些字段。CN 和 SAN 永不受影响，留空字段则保持动态' },
          { label: '公用名模式', text: '对于由 UCM 构建主题的模板，用固定文本和目录变量构建 CN，例如 {hostname}-WiFi 或 {displayName}。只有 CN 改变：SAN 和 SID 扩展保持为目录中的值。变量为空或 CN 超过 64 个字符时请求被拒绝；同一 CA 的证书已为另一个账户携带的主题也会被拒绝' },
        ]
      },
    ],
    tips: [
      '为 TLS 服务器、客户端和代码签名分别创建模板',
      '使用复制操作快速创建模板的变体，包括基于系统模板的变体',
      '带有自动注册标志的模板会在其详情的“标记”中列出 AD / Auto / ACL / Pinned',
    ],
  },
  helpGuides: {
    title: '证书模板',
    content: `
## 概述

证书模板定义签发证书时使用的默认值和约束。它们简化了证书创建流程，确保符合组织策略。

## 系统与自定义

每个模板都属于其中之一，显示在**来源**列中。

### 系统
安装时预置的模板：Web Server (TLS/SSL)、Email Certificate (S/MIME)、VPN Server、VPN Client、Code Signing、OCSP Signing、Client Authentication 和 Smartcard Logon。界面和 API 都会拒绝对它们进行编辑和删除。**复制**会为您生成一个可编辑的副本，供您在此基础上修改。

### 自定义
在此创建或导入的所有模板。它们可以自由编辑和删除。

在工具栏的来源筛选中选择**自定义**即可隐藏内置模板，只处理您自己的模板。此选择会被记住；如果还没有自定义模板，列表会说明这一点，点击**清除所有筛选**即可让内置模板重新显示。

证书颁发机构不是由模板创建的：请在**证书颁发机构**页面创建。

## 创建模板

1. 点击**创建模板**
2. 输入**名称**和可选描述
3. 选择模板**类型**：Web Server、Email、VPN Server、VPN Client、Code Signing、Client Auth、OCSP Signing、Smartcard Logon 或自定义。它决定密钥用途、扩展密钥用途和 SAN 的默认值，之后您可以再修改
4. 配置**主题默认值**（O、OU、C、ST、L、CN、Email）。Email 也会成为 SAN，无论证书类型如何
5. 选择**密钥用途**（数字签名、密钥加密等）
6. 从服务器已知的用途中选择**扩展密钥用途**（智能卡登录、时间戳、Microsoft RDP 等）
7. 设置**密钥类型**（RSA-2048、RSA-3072、RSA-4096、EC-P256、EC-P384、EC-P521、Brainpool EC-BP256/384/512 或 ML-DSA-44/65/87）、摘要和**默认有效期**（数量和单位，从秒到年，默认以天为单位，至少 60 秒）。摘要是签发 CA 的签名哈希，因此它仍适用于 RSA 或 EC CA 下的 ML-DSA 密钥；ML-DSA CA 会忽略它
8. 点击**创建**

## 使用模板

签发证书或签署 CSR 时，从下拉菜单中选择一个模板。模板会预填：
- 主题字段（可以覆盖）
- 密钥用途和扩展密钥用途
- 有效期

## Windows 自动注册标志

模板带有三个可选启用的标志，供 Windows 自动注册协议使用（XCEP/WSTEP，按 realm 在**注册 → Windows → 自动注册**下配置）：

- **允许自动注册**: 在证书注册策略中将模板通告为 \`autoEnroll=true\`，使经 GPO/Kerberos 认证的客户端在登录时自动请求它，无需用户操作。默认关闭: 与真实 ADCS 一样，没有此标志的模板仍可手动注册（MMC「申请新证书」、\`certreq\`），因为 Enroll 和 Autoenroll 是独立的权限。
- **从 Active Directory 构建主题**: 用于无人值守的 GPO 自动注册：从请求者的 AD 对象（通过 AD 连接器）派生证书的主题和 SAN，而不要求客户端提供。在 Kerberos 端点上，请求中指明的主题会被忽略，计算机账户会被拒绝；机器模板始终取计算机的 DNS 名称。
- **将注册限制为 AD 组**: 只有属于配置的 Active Directory 组的主体（包括嵌套成员）才能通过 Kerberos 认证端点针对此模板注册。输入组名或完整 DN；留空则允许任何已认证的主体，与真实 ADCS 的默认行为一致。用户名/密码端点不强制执行，因为它没有可检查的每请求身份。

带有这些标志的模板会在其详情的**标记**中列出 **AD**、**Auto** 和 **ACL**。

## 固定主题字段

模板可以**固定**组织类主题字段: **C、ST、L、O、OU**: 用于通过 WSTEP 签发的证书。固定的值会强制应用于每个签发的证书，覆盖客户端 CSR 或 Active Directory 派生为该字段提供的任何值。

- **Common Name 和 Subject Alternative Name 永不受影响**: 它们始终按请求者动态生成
- 留空字段则保持动态
- 带有固定字段的模板会在**标记**中列出 **Pinned**，固定的值会出现在模板详情的**注册**选项卡中

用它来保证自动注册的设备群拥有统一的组织身份（如固定的 \`O\` 和 \`C\`），无论每台 Windows 客户端提交什么。

## 公用名模式

对于 Windows 注册，由 UCM 构建主题的模板（计算机模板，或启用了**从 Active Directory 构建主题**的用户模板）可以从模式中取得 CN：固定文本和花括号中的变量，变量从请求者的目录对象读取，从不取自请求。

- **计算机模板**：\`{hostname}\`（不带 \`$\` 的账户名）、\`{fqdn}\`（其 dNSHostName）
- **用户模板**：\`{username}\`（sAMAccountName）、\`{upn}\`、\`{mail}\`、\`{displayName}\`、\`{givenName}\`、\`{surname}\`
- **两者皆可**：\`{domain}\`（对象 DN 的 DC 组件）、\`{realm}\`（配置文件的领域）
- \`{{\` 和 \`}}\` 表示字面花括号。未知变量、另一类型的变量，或在由请求者提供主题的模板上设置模式，都会在保存模板时被拒绝
- 未勾选**保留目录路径**：主题只有 CN，加上固定字段。勾选后：CN 之后是对象 DN 中其自身名称之后的部分（对于用户，电子邮件属性与无模式时相同）
- **只有 CN 改变**：SAN（计算机的 DNS 名称、用户的 UPN 和电子邮件）和 SID 扩展与无模式时相同，模式从不添加 SAN
- **拒绝，从不截断**：目录中为空的变量、超过 64 个字符或含控制字符的结果会拒绝请求；原因会指明模板和变量，并记录在审计日志中
- **每个账户一个主题**（RFC 5280），在签发时检查：同一 CA 的证书（无论其状态）已为另一个账户携带的主题会被拒绝（忽略大小写和多余空格），审计记录会写明该证书的序列号；同一账户可以续订和重新注册
- \`{displayName}\`、\`{givenName}\`、\`{surname}\` 和 \`{mail}\` 不唯一，\`{username}\` 或 \`{hostname}\` 在不同域之间也不唯一：请加入 \`{upn}\`、\`{fqdn}\`，或 \`{username}\`/\`{hostname}\` 加上 \`{domain}\` 或**保留目录路径**
- 使用证书**续订**时采用当前生效的模式，针对证书 SID 所指的账户；如果配置文件的连接器都找不到该账户，则拒绝续订
- 用户名/密码端点没有目录身份：模式不适用，由客户端提供主题

## 自定义扩展

模板可以添加 UCM 没有对应设置的扩展。每个扩展包含一个 **OID**、一个**关键**标志和**值**：扩展值的 DER 编码，十六进制。UCM 按原样复制这些字节，从不解析，因此请先用自己的工具检查编码。

- 使用该模板签发的每个证书都带有它们：签发表单、签署 CSR、绑定到该模板的 ACME 配置文件、SCEP 配置文件、WSTEP 和审批。续期时保留
- 签发表单可以为单个证书添加更多扩展；OID 与模板中某个扩展相同的条目会替换它
- UCM 自身设置的扩展（密钥用法、EKU、名称、密钥标识符、CRL 和 OCSP 指针、策略、名称约束、qcStatements……）会被拒绝：请使用它们各自的设置
- 不识别**关键**扩展的客户端必须拒绝该证书（RFC 5280，第 4.2 节）。除非所有依赖方都理解，否则请保持非关键

详情面板在“扩展”选项卡中列出证书和 CA 的此类扩展，每项包括其 OID、已知时的名称、关键性和值；对于证书，可用一个按钮复制完整的值。

## 复制模板

打开一个模板，然后在其 **⋯** 菜单中点击**复制**即可创建它的副本。修改副本不会影响原始模板。

## 导入和导出

### 导出
将模板导出为 JSON 文件以在其他 UCM 实例中使用。

### 导入
导入来源：
- **JSON 文件**: 上传模板 JSON 文件，单个模板或多个模板合并在一个文件中
- **JSON 粘贴**: 直接将 JSON 粘贴到文本区域

名称已存在的模板会被跳过，导入结果会说明哪些模板被跳过。

## 常用示例

### TLS 服务器
- 密钥用途：数字签名、密钥加密
- 扩展密钥用途：服务器认证
- 有效期：365 天

### 客户端认证
- 密钥用途：数字签名
- 扩展密钥用途：客户端认证
- 有效期：365 天

### 代码签名
- 密钥用途：数字签名
- 扩展密钥用途：代码签名
- 有效期：365 天

> 💡 模板提高一致性并减少手动配置中的人为错误。
`
  }
}
