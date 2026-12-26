export default {
  helpContent: {
    title: 'Windows',
    subtitle: '自动注册、Active Directory、Microsoft CA',
    overview: 'Windows 计算机和用户可自行获取证书；UCM 读取它们所属的目录，并可让 Microsoft CA 签名。',
    sections: [
      {
        title: '选项卡',
        items: [
          { label: '自动注册', text: '共享开关和服务名称、注册配置文件（每个领域一个）以及要放入组策略的策略 URL' },
          { label: 'Active Directory', text: '连接器：UCM 读取以命名计算机或用户的目录' },
          { label: 'Microsoft CA', text: '与 AD CS 的连接，在其单独章节中说明' },
        ]
      },
      {
        title: 'Windows 自动注册（XCEP/WSTEP）',
        content: '通过 MS-XCEP 策略发现和 MS-WSTEP 签发实现的原生 Windows 证书注册，支持 MMC/certreq 手动注册和无人值守的 GPO 自动注册。',
        items: [
          { label: '配置文件', text: '每个 Active Directory 领域一个配置文件，按客户端 Kerberos 主体的领域路由：各有自己的签发 CA 与策略 CA、模板子集、AD 连接器和 keytab；UsernamePassword 账户属于默认配置文件。列表由服务器分页和筛选（名称或领域、CA、状态：完整、缺少 keytab、连接器故障、已禁用）' },
          { label: '领域', text: '使用大写字母，与 KDC 的写法完全一致（CORP.EXAMPLE）：KDC 逐字符比较领域。没有领域的默认配置文件在设置领域前拒绝 Kerberos。已禁用的配置文件拒绝其领域的计算机；其密钥仍保留在提供的 keytab 中，以便按领域拒绝并审计' },
          { label: 'XCEP', text: '使 Windows 客户端能够在注册前发现可用的证书模板' },
          { label: 'WSTEP', text: '在发现策略后处理证书请求和续订' },
          { label: 'Kerberos/SPNEGO', text: '绑定用于静默 GPO 自动注册的 Kerberos 身份验证端点（所有配置文件共用一个 SPN，每个配置文件使用来自其领域域控制器的 keytab；表单按领域列出所选文件的条目，并标出不属于该配置文件的领域）' },
          { label: '设置清单', text: '每个配置文件的表单列出它还缺少的内容：领域、签发 CA、keytab、可访问的连接器、允许自动注册的模板、配置文件已启用' },
          { label: '策略 URL', text: '所有配置文件相同，均以 /service.svc 结尾：ADPolicyProvider_CEP_UsernamePassword 用于手动注册（默认配置文件），ADPolicyProvider_CEP_Kerberos 用于无人值守的 GPO 自动注册（按领域路由），ADPolicyProvider_CEP_Certificate 用于无需 Kerberos 的续订（按客户端出示的证书路由）。证书 URL 需要启用 mTLS 并信任配置文件的签发 CA 或其上级 CA，或由反向代理转发已验证的证书；在组策略中以“X.509 证书”身份验证类型注册它' },
          { label: 'AD 派生主题', text: '模板可以选择通过 AD 连接器从 Active Directory 派生其主题/SAN，用于无人值守注册' },
          { label: 'ML-DSA 模板 (v2.248)', text: '通过其密钥算法 OID 配合 Microsoft Software Key Storage Provider 公布，尚未使用真实 Windows 客户端测试，当 FIPS 模块不批准 ML-DSA 时在 FIPS 模式下隐藏。基于证书的续订无法使用 ML-DSA 证书（XML-DSig 没有 ML-DSA 签名）：请注册新证书' },
          { label: 'ECDSA 模板 (v2.251)', text: '在策略模式 3 中公布，以其曲线（ECDSA_P256、ECDSA_P384、ECDSA_P521）作为签名密钥和请求哈希，取模板摘要与曲线对应摘要中较强者。FIPS 模式之外的 RSA 模板仍为模式 2，此时 Windows 用 SHA-1 签署其 CMC 请求，UCM 予以接受（用 SHA-1 签名的普通 PKCS#10 仍会被拒绝）' },
          { label: '请求中指定的模板 (v2.252)', text: '每个策略都会公布其模板扩展（szOID_CERTIFICATE_TEMPLATE），Windows 会将其复制到请求中，因此即使另一个模板具有相同的 EKU，证书也会按客户端所选的模板签发。未指定模板的请求按其 EKU 匹配。所有 EKU 都不会签发给注册者的模板（例如 OCSP 签名）不会被公布，对它的请求会被拒绝' },
          { label: '模板与密钥 (v2.251)', text: '请求密钥必须与其所签发的模板相符：相同的曲线或 ML-DSA 参数集，或不更短的 RSA 密钥，因此 P-384 请求不再在共用同一 EKU 的 P-256 模板下签发。Windows 使用 ECDSA 密钥签名的请求信封可被接受' },
          { label: 'Windows 续期 (v2.248)', text: 'certreq ... Renew 以待续期的证书作为 TLS 客户端证书进行身份验证：需要启用 mTLS，且 WSTEP CA 或其某个上级 CA 受信任。自 3.0 起，只有通过 Windows 注册签发的证书才能这样续期：在界面中签发的证书会被拒绝，必须通过 Windows 注册重新签发。续期会保留被续期证书的模板和 EKU，并在 CSR 不含 SubjectAltName 时保留其 SubjectAltName (v2.252)' },
          { label: '按证书续期 (3.0)', text: '由证书所记录的配置文件（2.x 的 WSTEP 证书：默认配置文件）在其签发 CA 下服务；当该配置文件已被删除或已禁用时拒绝，每次拒绝都会连同配置文件和原因写入审计。只有 SID 会由该配置文件的连接器再次检查：已从组中移除的计算机在其证书被吊销前仍可续期。通过 TLS 时，要求配置文件的签发 CA 即 mTLS CA 或在其之下；其他配置文件通过 Kerberos 续期，由领域的配置文件提供服务，新证书会记录该配置文件' },
          { label: "短于一天的有效期", text: "配置文件的有效期至少为一小时，短于一小时的模板由 XCEP 按一小时公布、由 WSTEP 按一小时签发：配置文件表单会列出每个这样的模板，签发或续期的审计条目（对于需要审批的请求，则为审批的条目）会给出模板的有效期、被提升到的一小时，以及在实际签发更短时实际应用的有效期。策略的有效期上限和签发 CA 的到期时间在此之后应用，因此 WSTEP 仍可能签发不足一小时的证书；XCEP 不公布它们。Windows 将剩余不足一小时的证书视为已过期，而自动注册只在续期期内续期，续期期为有效期的五分之一：短于约 5 小时的证书永远不会被续期（请通过首次注册 URL 或脚本重新注册）；更长的证书只有在自动注册周期（每 8 小时一次，以及登录时）落在该期间开始与最后一小时之间时才会续期。Microsoft 建议续期期超过 8 小时。5 小时的阈值由两次测量推得（一小时从未续期，6 小时已续期），两者之间未作测量" },
          { label: '证书类型', text: '没有服务器身份验证时，带有电子邮件保护或 EFS 的模板签发 S/MIME 证书，带有客户端身份验证或智能卡登录的模板签发客户端证书：没有 SAN 的用户请求 CN=jdoe 不会从其 CN 得到 DNS 名称。没有密钥用法的请求会获得模板配置的密钥用法，否则获得该模板类型的默认值：S/MIME 或 EFS 为数字签名、密钥加密和不可否认性，智能卡登录为数字签名和密钥加密，客户端身份验证仅为数字签名。任何其他模板或无模板则签发服务器证书' },
          { label: 'Docker 中的 Kerberos', text: 'Docker 镜像包含 pyspnego 的 Kerberos 后端，因此 Kerberos 绑定在容器中的工作方式与 DEB 和 RPM 安装相同，但 FIPS 模式除外：镜像中的 Kerberos 库自行执行密码运算，不经过 FIPS 模块，因此该绑定在镜像中会被拒绝。在 FIPS 模式下，RHEL 上的软件包安装仅在启用 FIPS:AD-SUPPORT 加密子策略（须经您的 FIPS 审计员接受）时允许使用该绑定，此时 KRB5KDF 在模块之外运行，FIPS 就绪检查会对此发出警告。在 FIPS 模式下续订证书，请使用 Certificate 策略（/ADPolicyProvider_CEP_Certificate/service.svc），首次注册则通过 UsernamePassword 绑定' },
          { label: '撤除 Windows 注册', text: '当不再有任何配置文件（默认配置文件最后删除，前提是没有通过它签发的有效证书），且仍有开关、SPN 或模板标志时：一步关闭 XCEP、WSTEP 和 Kerberos 并清除 SPN，并从保持勾选的模板上清除“允许自动注册”和“从 Active Directory 构建主体”。随后该部分会说明仍有多少模板保留标志。关闭 WSTEP 会重新加载 TLS 监听器，从而解除 TLS 1.2 上限。需要 write:xcep、write:wstep 和 write:kerberos 权限，清除模板标志还需要 write:templates 与 read:templates（只有 read:templates 能看到模板名称）' },
          { label: "添加林", text: "一个五步向导（设置、AD 连接器、配置文件、Keytab、终端）为一个 Active Directory 林配置 Windows 注册：它启用共享开关并设置服务名称，先测试再创建 AD 连接器，创建或补全该域的配置文件，并在试运行后上传其 keytab。域控制器命令（服务账户、SPN、通过 ktpass 或 ktutil 生成 keytab）由服务名称、域和输入的账户组成；最后一步说明 GPO 和终端检查。关闭会保留每一步已保存的内容，重新打开时从中断处继续。该按钮需要 write:xcep、read:kerberos 和 write:kerberos 权限" },
        ]
      },
      {
        title: 'Active Directory 连接器',
        content: 'UCM 自身与 Active Directory 的 LDAP 连接，独立于在 SSO 下配置的任何 LDAP 提供程序，后者用于登录 UCM，前者用于与证书相关的 AD 查询。',
        items: [
          { label: '用途', text: '将 Kerberos 计算机或用户主体解析为其 AD 对象，以便 UCM 能像真实 Windows CA 一样派生证书主题/SAN' },
          { label: '连接器', text: '每个目录（林或域）一个，列出其领域、已读取的域 SID 及健康状态。仍被 Windows 注册配置文件使用的连接器无法删除，拒绝时会列出这些配置文件，每个都链接到其编辑器' },
          { label: '字段', text: '名称、域控制器（每行一个，各用自己的主机名，按顺序尝试并支持故障转移）、端口、可选 CA 验证的 LDAPS、Base DN、Bind DN 和密码（连接器启用时两者均为必填）' },
          { label: '已禁用的连接器', text: '已禁用的连接器不做任何查询，但在没有启用的连接器、SPN 或 keytab 指明领域时，其 Base DN 仍作为最后手段指明默认配置文件的领域' },
          { label: '测试连接', text: '保存前验证连通性和凭据；测试同时读取域 SID' },
          { label: '健康检查', text: '每个域控制器按健康检查间隔通过真实绑定进行探测；无法访问的域控制器在注册时会被跳过，直到恢复。结果显示在设置行和每个域控制器旁' },
        ]
      },
    ],
    tips: [],
    warnings: [],
  },
  helpGuides: {
    title: 'Windows',
    content: `
## 概述

Windows 计算机和用户可自行获取证书；UCM 读取它们所属的目录，并可让 Microsoft CA 签名。

## Windows 自动注册（XCEP/WSTEP）

通过 **MS-XCEP**（策略发现）和 **MS-WSTEP**（证书签发和续订）实现的原生 Windows 证书注册：与真实 ADCS 用于 MMC“申请新证书”、\`certreq\` 和无人值守 GPO 自动注册的协议相同。

### 配置文件

每个 Active Directory 领域一个**配置文件**。UCM 按客户端 Kerberos 主体的领域把客户端路由到其配置文件：每个配置文件都有自己的签发 CA 与策略 CA、模板、AD 连接器和 keytab；UsernamePassword 账户属于默认配置文件。列表由服务器分页和筛选（名称或领域、CA、状态），因此一百个配置文件与一个一样快：
- **领域**: 使用大写字母，与 KDC 的写法完全一致（\`CORP.EXAMPLE\`）：KDC 逐字符比较领域，小写名称永远无法匹配票证。表单会拒绝并说明原因
- **连接器**: 为该领域服务的 AD 连接器。其域与配置文件的领域不同时，表单会警告但不阻止；选择其中任一项时，服务器会检查这一组合
- **签发 CA** 和 **策略 CA**: 负责签发的 CA，以及 XCEP 公布的 CA（为空时使用签发 CA）。策略标识符和模板 OID 属于配置文件：在创建时确定，任一 CA 更改时都不会改变
- **模板**: 提供的子集；未勾选任何模板时提供该 CA 的模板。所需的 AD 组和固定的主题字段可在整个配置文件范围内替代模板自身的设置
- **状态**: 完整、缺少 keytab、连接器故障或已禁用。已禁用的配置文件拒绝其领域的计算机；其密钥仍保留在提供的 keytab 中，以便按领域拒绝并审计

**默认配置文件**是 2.x 安装升级而来的那个；它为 UsernamePassword 绑定提供服务并持有其账户。新安装没有默认配置文件：只要还没有配置文件是默认的，配置文件编辑器就会提供**默认配置文件**选项（新建或已保存的配置文件均可），勾选后即显示这些账户。之后无论在此界面还是通过 API，都不能撤销或转移默认配置文件；它只能作为最后一个配置文件被删除。没有领域时，在设置领域（使用大写，或从其 keytab 读取）之前会拒绝 Kerberos；界面会提示这一点。

### 设置清单（按配置文件）

配置文件表单列出该配置文件还缺少的内容：领域、签发 CA、keytab、已选择时可访问的连接器、允许自动注册的模板，以及配置文件已启用。

### 策略发现 (XCEP)

- **证书颁发机构**: 公布其模板并通过该配置文件签发证书的 CA
- **有效期（天）**: 请求未匹配任何模板时，通过 WSTEP 签发的证书的有效期；匹配到模板时，使用该模板自身的有效期

密钥类型为 **ML-DSA** 的模板通过其密钥算法 OID 公布，配合 Microsoft Software Key Storage Provider 和仅签名的密钥规格。当 FIPS 模块不批准 ML-DSA 时，它在 FIPS 模式下隐藏，且尚未使用真实 Windows 客户端测试注册。

**ECDSA** 模板在策略模式 3 中公布，以其曲线（\`ECDSA_P256\`、\`ECDSA_P384\`、\`ECDSA_P521\`）作为签名密钥和请求哈希，取模板摘要与曲线对应摘要中较强者；FIPS 模式之外的 RSA 模板仍为模式 2，该模式不指定请求哈希：Windows 此时用 SHA-1 签署其 CMC 请求，UCM 按这些客户端的要求予以接受；用 SHA-1 签名的普通 PKCS#10 仍会被拒绝。请求密钥必须与其所签发的模板相符：相同的曲线或 ML-DSA 参数集，或不更短的 RSA 密钥 (v2.251)。

指明其模板的请求，无论是通过 OID（\`szOID_CERTIFICATE_TEMPLATE\`）还是名称（\`szOID_ENROLL_CERTTYPE\`），都会按该模板签发；CA 未提供或未启用的模板、两个名称对应两个模板，或模板不签发的 EKU，都会被拒绝。每个策略都会公布其模板的 \`szOID_CERTIFICATE_TEMPLATE\` 扩展，Windows CertEnroll 会将其复制到请求中，因此 EKU 相同的两个模板可以区分 (v2.252)。未指明模板的请求按其 EKU 匹配模板。所有 EKU 都不会签发给注册者的模板（例如 OCSP 签名）不会被公布，对它的请求会被拒绝。证书带有其模板的 EKU，而不是请求所要求的 EKU。

WSTEP 仅提供 Issue 请求类型（续期也包括在内），并拒绝 \`wsu:Timestamp\` 已过期超过 5 分钟的消息。普通 PKCS#10 或 CMC 请求按其内容识别，与其 ValueType 无关，每个应答在证书之外还附带 CMC Full PKI Response。

### Kerberos / SPNEGO

绑定用于静默 GPO 自动注册的、经 Kerberos 身份验证的 XCEP/WSTEP 端点，使计算机和用户通过其 Kerberos 票证进行身份验证，而不是弹出凭据提示：
- **服务主体名称 (SPN)**: 例如 \`HTTP/ucm.example.com@EXAMPLE.COM\`，与 XCEP、WSTEP 和 Kerberos 开关一样由所有配置文件共用
- **Keytab**: 每个配置文件一个，在其领域的域控制器上使用 \`ktpass\` 或 \`ktutil\` 生成。每个条目都必须是 \`HTTP/<host>@<realm of the profile>\`；表单按领域列出所选文件的条目，并标出不属于该配置文件的领域。所有配置文件的 keytab 合并为一个文件提供

> ⚠ Kerberos 需要服务器端的 **\`gssapi\` 后端**（Python 的 \`gssapi\` 和 \`krb5\` 模块，均由 \`pyspnego[kerberos]\` 安装，加系统 Kerberos 库）：仅有基础 SPNEGO 包是不够的。没有它，即使在此处启用，Kerberos 身份验证也无法工作，且不会公布 Kerberos 绑定；该标签页会显示警告。

Docker 镜像自 v2.251 起包含此后端。

**添加林**：该选项卡的按钮打开一个向导，分五步配置一个 Active Directory 林：共享开关和服务名称（SPN \`HTTP/<host>\`，由所有林共享，一旦提供了 keytab 即为只读）、创建前先测试的 AD 连接器、其域的配置文件、keytab，然后是 GPO 和终端检查。域控制器命令（服务账户、SPN、对新账户用 \`ktpass\` 或对现有账户用 \`ktutil\` 生成 keytab）由服务名称、域和输入的账户组成，因此此处不再重复；keytab 先试运行，再上传。每一步都通过与该选项卡相同的路由保存，关闭会保留已保存的内容。

**撤除 Windows 注册**：当不再有任何配置文件，且仍有开关、SPN 或模板标志时，配置文件下方的操作会一步关闭 XCEP、WSTEP 和 Kerberos 并清除 SPN。它列出仍带有**允许自动注册**或**从 Active Directory 构建主体**的模板，全部默认勾选：勾选的模板失去这两个标志，取消勾选的模板保留标志，随后该部分会说明仍有多少模板保留标志（若重新开启 Windows 注册，仍带标志的模板会再次被提供）。勾选的用户模板若其通用名称模式需要**从 Active Directory 构建主体**，也会失去该模式，对话框会标明这一点。请先删除配置文件（通过其签发过有效证书的配置文件会被拒绝：请先吊销这些证书；默认配置文件最后删除），再删除 AD 连接器。关闭 WSTEP 会重新加载 TLS 监听器，从而解除 HTTPS 端口的 TLS 1.2 上限。该操作需要 write:xcep、write:wstep 和 write:kerberos 权限，清除模板标志还需要 write:templates 与 read:templates（只有 read:templates 能看到模板名称）。手动安装的 Kerberos 库会保留：管理指南说明了如何移除。

### 注册策略 URL

所有配置文件相同：Kerberos 按领域路由客户端，证书 URL 按其出示的证书路由。
- **用户名/密码** (\`/ADPolicyProvider_CEP_UsernamePassword/service.svc\`): 需要输入凭据；用于交互式的“申请新证书”注册，不需要 Active Directory
- **Kerberos** (\`/ADPolicyProvider_CEP_Kerberos/service.svc\`): 无需凭据提示；需要已加入域的客户端和 GPO 配置
- **证书** (\`/ADPolicyProvider_CEP_Certificate/service.svc\`): 无需凭据提示，也无需 Kerberos：客户端以其当前证书作为 TLS 客户端证书进行身份验证，并读取该证书所属配置文件的策略（见下文）。需要启用 mTLS 并信任配置文件的签发 CA 或其上级 CA，或由终止 TLS 的反向代理转发已验证的证书；mTLS 关闭期间，该标签页会显示警告。在组策略中，以 **X.509 证书**身份验证类型和优先级 1 添加它，并与用于首次注册、数字更大（例如 10）的 URL 并列：Windows 优先尝试数字最小的

### 证书续订绑定

除用户名/密码和 Kerberos 外，WSTEP 还支持**客户端证书续订**，与真实 ADCS CES 端点一致：客户端证明其持有 **UCM 自身签发**的证书的私钥，方式是将其作为 TLS 客户端证书出示（Windows 的做法），或对续订请求 (RST) 进行 XML-DSig 签名。出示的证书会与所配置 CA 存储的证书进行**逐字节**比对：仅凭序列号或主题永远不够。这使 Windows 客户端可以使用其当前证书无人值守地续订，无需凭据或 Kerberos 票证。

这样的客户端通过**证书策略 URL**（\`/ADPolicyProvider_CEP_Certificate/service.svc\`）发现策略，条件与续订相同：证书存储在此，经 Windows 注册在已启用的配置文件下签发，未吊销、未过期、未被取代，由配置文件的签发 CA 或其列出的原 CA 签发，并作为 TLS 客户端证书出示（启用 mTLS，或由代理转发）。客户端读取该配置文件的模板，这些模板按基于密钥的续订公布：此 URL 仅用于续订。续订沿用证书的主题和 SAN，用其密钥签署请求，由 Windows 将旧证书存档。没有 Kerberos 的客户端（例如在 FIPS 模式下 Kerberos 绑定被拒绝时）因此先通过用户名/密码注册一次，之后仅凭其证书续订。

要让自动注册使用此 URL，Windows 需要：启用组策略 **Certificate Services Client - Auto-Enrollment**，并勾选其两个复选框 **Renew expired certificates, update pending certificates, and remove revoked certificates** 和 **Update certificates that use certificate templates**（以上策略名称均为 Windows 英文版中的名称）；此 URL 的条目和首次注册的条目均勾选 **Enable for automatic enrollment and renewal** 复选框；此 URL 的条目与首次注册的条目使用相同的策略 ID，因此两者必须提供同一配置文件；以及模板中包含扩展密钥用法 **Client Authentication**（客户端身份验证），因为证书以 TLS 客户端身份进行验证。此后，证书一进入续订期，自动注册便通过此 URL 续订：Windows 会等到证书生命周期的 80%，并等到 UCM 公布的续订期，即模板有效期的 20%（Microsoft 建议续订期超过 8 小时）。最初通过用户名/密码注册的证书，在两者共享配置文件的策略 ID 时，可通过此 URL 续订。剩余时间不足一小时的证书会被 Windows 视为已过期：自动注册随即请求新证书，而此 URL 无法提供，每个周期都会记录事件 80、82 和 13（\`NTE_SILENT_CONTEXT\`）；请通过首次注册 URL 重新注册该计算机。未启用自动注册策略或未勾选该复选框时，Windows 不会请求任何内容：没有任何请求到达 UCM，两端也都没有错误；\`certreq -machine -q -enroll -cert <thumbprint> renew\` 在两种情况下均可续订。

XML-DSig 没有 ML-DSA 签名方法，因此 **ML-DSA** 证书无法通过此方式续订：UCM 会在拒绝信息中指明该密钥，客户端需改为注册新证书。

Windows 也可以用 \`certreq ... Renew\` 续期，以待续期的证书作为 TLS 客户端证书进行身份验证：请启用 mTLS，且 WSTEP CA 或其某个上级 CA 受信任。续期会保留被续期证书的模板和 EKU (v2.248)。自 3.0 起，只有通过 Windows 注册签发的证书才能这样续期：在界面中签发的证书会被拒绝（\`not issued through Windows enrollment\`），必须通过 Windows 注册重新签发。

自 3.0 起，按证书续期由证书所记录的配置文件（2.x 的 WSTEP 证书：默认配置文件）在该配置文件的签发 CA 下服务；当该配置文件已被删除或已禁用时拒绝，每次拒绝都会连同配置文件和原因写入审计。只有 SID 会由该配置文件的连接器再次检查：请吊销已从组中移除的计算机的证书。TLS 客户端证书仅适用于其签发 CA 即 mTLS CA 或在其之下的配置文件，以及该配置文件所列的原 CA（见下文）：监听器不信任的证书会在 TLS 握手期间被拒绝，UCM 看不到请求，因此 UCM 不会记录审计（请查看客户端输出和服务日志）。其他配置文件只能通过 Kerberos 续期（由主体所在领域的配置文件提供服务，新证书会记录该配置文件）；若 Kerberos 拒绝（请求者已从 AD 组中移除、配置文件已禁用），则无法续期。Kerberos keytab 会保留已禁用配置文件的密钥，因此其请求会被拒绝并留下审计条目：只有删除该配置文件才会移除这些密钥。

通过 Kerberos 时，如果请求由请求者自己持有的、属于该配置文件的有效证书签名，且请求指定的是该证书的模板（或该证书没有模板，如 3.0 之前签发的证书），则会续期该证书：被续期的证书会被标记为已被新证书取代，与证书绑定上一致，审计条目为 \`certificate.renewed\`，Webhook 为 \`cert.renewed\`，对它再次续期在两种绑定上都会被拒绝（\`Renewed certificate superseded by a newer one\`）。指定其他模板的请求属于注册（\`certificate.issued\`），即使用于签名的证书已被续期也是如此。更换配置文件的签发 CA 后，原 CA 的证书以同样方式续期：由新 CA 签发，审计条目 \`certificate.renewed\` 会记录旧序列号和旧 CA。

更换配置文件的签发 CA 后，原 CA 会列在该配置文件的**仍可续期的原 CA**下，变更审计也会注明。UCM 在该配置文件下由列表中某个 CA 签发的证书，在两种绑定上按相同规则续期（相同模板、相同主题、有效且有记录）：由当前 CA 签发新证书，旧证书被标记为已被取代，\`certificate.renewed\` 会记录旧序列号和旧 CA。被移出列表、已吊销或已删除的原 CA 自此不再续期任何证书：证书绑定会拒绝续期，通过 Kerberos 时该请求按注册处理。列表只会缩小：要停止某个 CA 的续期（例如其被攻破后），请将其移除；从未作为该配置文件签发 CA 的 CA 无法列入。启用 mTLS 时，TLS 监听器还会信任列表中每个不在 mTLS CA 之下的原 CA，使使用该 CA 证书的 \`certreq ... Renew\` 能到达 UCM；更改其信任内容的保存会重新加载 TLS 监听器（HA 中为滚动重启）。监听器仅凭原 CA 放行的客户端证书只能用于 WSTEP 续期和按证书发现策略，其他一概不可用：证书登录、EST 和所有其他路由都看不到它；而在信任某个原 CA 期间，这一点适用于其颁发者不是 UCM 中 mTLS CA 之下任一 CA 的所有客户端证书。

### SID 安全扩展 (KB5014754)

在**经 Kerberos 身份验证的签发**中，UCM 会在签发证书的 Microsoft SID 安全扩展（\`szOID_NTDS_CA_SECURITY_EXT\`）中嵌入请求者的 AD SID。域控制器将其用于**强证书映射**（KB5014754）：自 AD 对基于证书的身份验证（智能卡登录、PKINIT）强制执行强映射以来，这是必需项。启用 AD 连接器时，SID 无法解析的请求会被拒绝而不是在没有它的情况下签发，其中也包括来自连接器域之外的领域的主体。WSTEP、EST 或 SCEP 续期会沿用被续期证书的 SID 扩展，绝不采用 CSR 中的 SID；启用 AD 连接器时，该 SID 必须仍对应目录中的某个账户。

### AD 派生主题

证书模板可以选择**从 Active Directory 构建主题**（模板 → 注册）：对于无人值守的 GPO 自动注册，主题和 SAN 通过 AD 连接器从请求者的 AD 对象派生，而不要求客户端提供：与真实 ADCS 模板配置自动注册的方式一致。与此独立，**允许自动注册** 会在证书注册策略中将模板公布为 \`autoEnroll=true\`，使经 GPO/Kerberos 身份验证的客户端在登录时自动请求它。在 Kerberos 端点上，此类模板以及每个机器模板（Web 服务器、VPN、OCSP 签名类型）的主题始终来自 Active Directory，无论请求写了什么：机器模板取计算机的 DNS 名称，用户账户不能使用它，而“从 Active Directory 构建主题”的模板不能给计算机使用。两者都不是的模板，只要配置了其 EKU，就沿用客户端提供的主题，用户名/密码端点上的每个模板也是如此，因为它们没有可用来构建主题的目录身份。在 Kerberos 端点上，未匹配任何模板的请求也从 Active Directory 获取主题：计算机用其 DNS 名称，用户仅在有模板选择启用时才可以，否则会被拒绝。

## Active Directory 连接器

UCM 自身与 Active Directory 的 LDAP 连接，独立于在 SSO 下配置的任何 LDAP 提供程序。后者用于登录 UCM；前者用于与证书相关的 AD 查询，且无论是否配置了 SSO 均可独立工作。

- **连接器**: 每个目录（林或域）一个，在模块 → Windows → Active Directory 中列出其名称、领域、已读取的域 SID 及健康状态。Windows 注册配置文件会指定为其领域服务的连接器；仍被配置文件使用的连接器无法删除，拒绝时会列出这些配置文件，每个都链接到其编辑器
- **用途**: 将 Kerberos 计算机或用户主体解析为其 AD 对象，以便 UCM 能像真实 Windows CA 一样派生证书主题/SAN
- **域控制器**: 每行一个，各用自己的主机名（不含端口和协议），按顺序尝试：某个域控制器宕机时，查询会故障转移到下一个。仅域名会导致证书验证失败，因为域控制器证书只包含其自身主机名
- **LDAPS**: 切换以通过 SSL/TLS 使用 LDAP；**验证 SSL 证书** 验证域控制器的证书（当证书不受公共信任时，可选地针对自定义 CA 证书包进行验证）
- **Base DN** 和 **Bind DN / 密码**: 域的基础 DN，带有其 DC 组成部分（\`DC=corp,DC=example\`，它同时命名所提供的 Kerberos 领域），位于域控制器端口（389 或 636，而非全局编录）上，以及用于查询的服务账户；连接器启用时，Bind DN 和密码均为必填
- **测试连接**: 保存前验证连通性和凭据
- **健康检查间隔**: 每个域控制器按此间隔通过真实绑定进行探测；无法访问的域控制器在注册时会被跳过，直到恢复。结果显示在连接器行和每个域控制器旁
- **已禁用的连接器**: 已禁用的连接器不做任何查询，但在没有启用的连接器、SPN 或 keytab 指明领域时，其 Base DN 仍作为最后手段指明默认配置文件的领域

要在组策略中注册的证书注册策略 URL 对所有配置文件相同，显示在模块 → Windows → 自动注册中。
`
  }
}
