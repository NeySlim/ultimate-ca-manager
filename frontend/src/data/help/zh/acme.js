export default {
  helpContent: {
    title: 'ACME',
    subtitle: '自动化证书管理',
    overview: 'UCM 支持两种 ACME 模式：ACME 客户端用于从任何符合 RFC 8555 的 CA（Let\'s Encrypt、ZeroSSL、HARICA 等）获取公共证书；本地 ACME 服务器用于内部 PKI 自动化，支持多 CA 域名映射。',
    sections: [
      {
        title: '选项卡',
        items: [
          { label: '账户', text: '页面首先显示服务器账户：按状态筛选、联系人、创建于、状态和订单。账户打开其详情，含账户、订单和质询选项卡，以及停用账户…（不可撤销，RFC 8555 §7.3.6）和删除' },
          { label: '复制目录 URL', text: '位于页面标题：ACME 客户端指向的目录 URL' },
          { label: '选项卡', text: '页面标题下方的选项卡通往各个视图，分为三组：本地 ACME 服务器（账户、订单、域名、EAB 凭据、设备、设置）、客户端（设置、订单、上游 CA、DNS 提供商、域名）以及已签发证书。选项卡显示其视图所列项目的数量；方向键可在选项卡之间切换，命令面板可按名称找到每个视图。放不下的选项卡会连同计数一起移入行末的“更多”；当前显示的视图始终留在行中。地址会保留视图（?tab=）' },
          { label: '客户端设置', text: '一个表单，一次请求保存；先检查服务器限制（续期 1 到 60 天、DNS 等待、TLS-ALPN 端口）' },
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
        title: 'ACME 客户端',
        items: [
          { label: '客户端', text: '从任何 ACME CA 请求证书，Let\'s Encrypt、ZeroSSL、HARICA 或自定义' },
          { label: '客户端订单', text: '客户端订单有自己的视图，按状态筛选，行内显示续期失败，详情中提供其状态允许的操作' },
          { label: '证书颁发机构 (CA)', text: '每个 CA 可以有多个账户，多个账户可以共享同一个目录 URL（例如两个 Let\'s Encrypt 账户用于管理分离）；目录 URL 留空默认为 Let\'s Encrypt 生产环境' },
          { label: '自定义服务器', text: '设置自定义 ACME 目录 URL 以使用任何符合 RFC 8555 的 CA' },
          { label: 'EAB', text: '支持外部账户绑定，用于需要预注册的 CA（ZeroSSL、HARICA 等）' },
          { label: '密钥类型', text: '证书密钥支持 RSA-2048、RSA-4096、ECDSA P-256、ECDSA P-384、Brainpool P-256 或 P-384、ML-DSA-44、ML-DSA-65 或 ML-DSA-87；不含 ML-DSA 的构建中不提供 ML-DSA，FIPS 模块不批准它时 FIPS 模式下也不提供。已配置但本实例无法生成的默认类型会使订单失败，而不是回退到 RSA-2048 (v2.248)' },
          { label: 'FIPS 模式下重用密钥', text: '当 FIPS 模式不认可源证书的密钥（包括 ML-DSA）时，拒绝重用该密钥 (v2.248)' },
          { label: '账户密钥', text: 'ACME 账户密钥支持 ES256 (P-256)、ES384 (P-384) 或 RS256 算法' },
          { label: 'DNS 提供商', text: '配置 DNS-01 挑战提供商（Cloudflare、Route53、Tencent DNSPod、Plesk 等）。Plesk 通过其 XML API；对于自签名面板可关闭 Verify TLS Certificate，并可添加 DNS 传播延迟' },
          { label: '自定义命令', text: '运行主机管理员安装在 /etc/ucm/dns-hooks 中的钩子来创建/删除 TXT 记录的 DNS 提供商类型，记录详情通过 DOMAIN、RECORD_NAME、RECORD_VALUE、TTL、ACTION 环境变量传递。命令先写钩子文件名（不含路径），再写其参数；不经过 shell，超时可配置' },
          { label: '域名', text: '将域名映射到 DNS 提供商以进行自动验证' },
          { label: 'HTTP-01', text: 'UCM 在 HTTP 协议端口（默认 8080）的 /.well-known/acme-challenge/ 下提供其待处理订单的 challenge 文件：请将域名 80 端口上的该路径转发到 UCM。验证会先检查该文件，HTTP-01 订单会自动续期' },
          { label: '原地续期 (v2.251)', text: '续期保留证书的 id 和 refid，因此 HTTPS 绑定、部署绑定和 Webhook 会随之更新。先前续期中作为新行导入的证书仍保留在清单中：请手动归档或删除' },
          { label: '中断的订单 (v2.251)', text: '因重启而停在处理中的订单会在约 15 分钟内带着提示信息回到待处理状态，可执行 Verify Challenge。重启或导入失败之前 CA 已签发的证书，可通过 Check Status、完成订单或下一次续期取回' },
          { label: '过期的待处理订单 (v2.251)', text: '续期任务会移除待处理超过 7 天、且其在 CA 的订单已过期或过期时间未知的订单，连同其 TXT 记录，并为每次移除记录审计。验证失败的订单的 TXT 记录在其变为无效后移除' },
          { label: '订单列表 (v2.251)', text: '客户端订单视图加载全部订单（最多 5000 个），每次四页，并在 Retry-After 之后重试被 429 拒绝的页。仍缺失的页会保留已获取的订单，并提示列表不完整' },
          { label: '续期失败 (v2.251)', text: '订单会显示其续期失败次数、最后一次错误及其日期。计划续期失败 5 次后，每天重试一次；每次失败（包括手动续期）都会触发 acme_order.renewal_failed 事件' },
          { label: '按订单自动续期 (v2.251)', text: '选中订单后会显示“自动续期”开关，用于停止或恢复其续期。吊销后删除证书会关闭其订单的续期，并给出提示' },
          { label: '订单的 DNS 提供商 (#495)', text: '选中的 DNS-01 订单可选择 DNS 提供商（包括手动提供商），列表中勾选的订单可通过“更改 DNS 提供商”一起改用，每个订单单独判断。下次续期使用新的提供商；代理订单、另一订单的续期、HTTP-01 订单和进行中的订单会被拒绝' },
          { label: '一次一个续期 (v2.251)', text: '续期或完成订单会锁定该订单：此时再启动第二个会得到 409，调度器也会跳过该订单' },
          { label: '缺少账户或提供商 (v2.251)', text: '其 CA 账户已被删除、DNS 提供商已被禁用，或重用了已删除证书的密钥的订单，会在到达 CA 之前停止，并给出应执行操作的提示。已签发订单仍通过某个 CA 账户续期时，删除或停用该账户会被拒绝 (409)' },
          { label: '已泄露的密钥 (v2.251)', text: '无论由哪个 CA 签发其证书，因泄露而吊销的密钥都会在请求时以及续期创建订单之前被拒绝 (409)，即使该证书已被删除。设置为重用此类密钥的续期会改为生成新密钥' },
          { label: 'CA 处的吊销', text: '通过 ACME 获取的证书（由客户端获取，或由代理在 UCM 持有的上游账户下获取）被吊销时，也会在该 CA 处吊销，无论是单独吊销、批量吊销、通过已批准的请求、作为用户证书、随其所属的注册或用户一并吊销、作为成对证书的关联成员，还是通过其密钥在 UCM 自己的 ACME 服务器上吊销。如果 CA 未确认，该吊销会保持待处理状态，并由续期任务再次发送；挂起仅保留在 UCM 中，因为 ACME 没有挂起。如果 UCM 没有任何账户可以代为吊销，则仅在本地吊销，并会有警告提示直接在该 CA 处吊销。当原因为 keyCompromise、affiliationChanged、superseded、cessationOfOperation 或 privilegeWithdrawn 时会发送该原因' },
          { label: '续期时吊销 (v2.251)', text: '启用“续期后吊销旧证书”（本地 ACME › 续期策略）后，当本地原因为 keyCompromise、affiliationChanged、superseded 或 cessationOfOperation 时，CA 会收到该原因，否则不带原因。吊销失败时，续期任务会重试直到证书过期，并触发 acme_order.revocation_failed' },
          { label: '续期阈值 (v2.249)', text: '“到期前天数”在 CA 未建议续期窗口 (ARI) 时生效。有效期短于该阈值 1.5 倍的证书改为在其最后三分之一时段内续期' },
          { label: '长名称 (v2.249)', text: '超过 64 个字符的首个名称仅放入主题备用名称并标记为关键，而不会导致完成订单失败' },
          { label: '域名与通配符 (v2.252)', text: '同时包含域名及其通配符的订单，在共用名称下每个授权获得一个 TXT 值，DNS 提供商会将每个值添加在其他值旁边。DuckDNS、Hurricane Electric 和 FreeDNS 每个名称只保留一个值，因此这类订单会在询问 CA 之前被拒绝，在同一子域名下包含两个主机的 DuckDNS 订单也是如此：请分开提交，一个接一个' },
          { label: 'TXT 清理 (v2.252)', text: '清理只移除其订单的 TXT 值，因此其他订单，或共用该名称的通配符和根域名，会保留各自的值。DuckDNS、Hurricane Electric 和 FreeDNS 每个名称只保留一个值：仅当没有其他进行中的订单使用该名称时才会清除' },
          { label: '名称唯一 (v2.251)', text: '创建和重命名时，已被使用的 DNS 提供商或外部 CA 账户名称会被拒绝 (409)。升级时，先前重复的名称按创建先后依次重命名为“名称 (2)”、“名称 (3)”' },
          { label: 'Vercel 团队 (v2.251)', text: 'Vercel 提供商可为团队所拥有的域名填写可选的 Team ID' },
          { label: 'RFC 2136 提供商 (v2.252)', text: 'DNS 服务器可以是主机名。已填写的区域用于其内部的名称；对于其他名称，或区域为空时，区域从所配置服务器返回的 SOA 读取，再从系统解析器读取' },
          { label: 'ARI 续期时间 (v2.252)', text: 'CA 建议续期窗口时，每张证书在窗口内一次性随机抽取的时刻之前的最后一次 6 小时轮询中续期。窗口会在 CA 的 Retry-After 之后再次检查，间隔限制在一分钟到一天之间，证书过期后不再检查（RFC 9773）' },
          { label: 'CA 错误 (v2.252)', text: '不是 ACME 问题的 CA 错误页面（例如 HTML 503）会连同其 HTTP 状态和 Retry-After 一并报告' },
          { label: 'RcodeZero 令牌 (v2.251)', text: 'RcodeZero 需要具有区域读写权限的 API 令牌，而不是仅限 ACME 权限的令牌' },
          { label: 'Checkdomain (v2.251)', text: 'Checkdomain 按其 API 文档，在读取所有页之后，通过重写不含该值的区域记录来移除值。SOA、根域名 NS 和生成的 www 副本不在重写范围内' },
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
          { label: '请求的日期 (v2.252)', text: '订单可以请求 notBefore 和 notAfter（cert-manager 的 duration、lego 的 --not-after）：证书恰好带有这些日期。长于配置文件有效期、超出签发 CA 有效期、被策略禁止或已过去的窗口会被拒绝，而不是以其他日期签发' },
          { label: '到期 (v2.252)', text: '超过到期时间的订单，或其有效授权已过期的订单，无法再完成：它会变为 invalid，客户端需要重新下单。已过期的有效授权显示为 expired' },
          { label: '挑战 (v2.252)', text: '以空负载读取挑战绝不会启动其验证：客户端为此提交 {}。tls-alpn-01 证书必须恰好以被验证的名称或 IP 地址作为其主题备用名称' },
          { label: 'CAA 标识 (v2.252)', text: '目录将已配置的 CAA 标识符作为 caaIdentities 公布，否则使用公开的 ACME 主机，完成订单时用同一列表检查 CAA 记录' },
        ]
      },
      {
        title: 'ACME 代理',
        items: [
          { label: '设置代理', text: '“设置代理”（位于 ACME 客户端的任一视图）分四步完成设置：DNS 提供商（先创建，再测试）、其区域（逐个测试，再添加）、上游 CA 账户（现有账户，或按预设创建：默认 Let\'s Encrypt，另有 ZeroSSL、Google Trust Services、HARICA、其他 CA；依次测试、创建、注册，然后放到 /acme/proxy/directory 或其专用路径），最后给出代理 URL 以及可复制的 certbot、acme.sh 和 Traefik 配置。每一步在点击“下一步”时保存：关闭对话框会保留已保存的内容，下次打开时继续' },
          { label: '上游 CA 账户', text: '选择“证书颁发机构 (CA)”中的一个账户：其目录 URL（Let\'s Encrypt、ZeroSSL、任何 RFC 8555 CA）和 EAB 凭据在该账户上设置' },
          { label: '账户状态', text: '显示UCM是否已在上游CA注册。账户在首次代理请求时自动注册' },
          { label: '测试连接', text: '验证与上游CA的连接性并检查是否需要EAB凭据' },
          { label: '重置账户', text: '清除所选 CA 账户的上游注册以强制重新注册' },
          { label: 'EAB凭据', text: '需要EAB的CA的External Account Binding凭据（如ZeroSSL、Google Trust），在“证书颁发机构 (CA)”中的 CA 账户上输入' },
          { label: 'DNS挑战', text: 'UCM使用配置的DNS提供商代表客户端处理DNS-01挑战' },
          { label: '清除被替换的证书', text: '可选开关：当代理订单 finalize 时，删除之前由代理订单为完全相同域名集合导入的证书。已吊销证书始终保留；非代理证书绝不受影响。默认关闭' },
                  { label: '客户端预检 (v2.217)', text: '代理还会发布用每个客户端账户密钥计算的 dns-01 TXT 值：lego/Traefik/Caddy 的传播预检无需禁用即可通过，但 DuckDNS、Hurricane Electric 和 FreeDNS 例外，它们只保留一个值：请在这些提供商上禁用客户端预检；重试的 new-order 会返回该账户仍在等待的订单' },
                  { label: '客户端兼容性 (v2.246)', text: '要求 EAB 时，onlyReturnExisting 查询以及使用已注册密钥的 new-account 会返回现有账户 (cert-manager)。账户 URL 可响应读取、联系信息更新和停用，并接受授权停用 (lego)，challenge 响应带有 Link rel="up"' },
          { label: '上游错误 (v2.252)', text: '上游 CA 的错误会连同其类型（rateLimited、badCSR、rejectedIdentifier、alreadyRevoked 等）、状态、子问题和 Retry-After 一并传给客户端。与代理自身上游账户有关的错误仍为 serverInternal' },
          { label: '配置文件与有效期 (v2.252)', text: '目录列出上游 CA 的配置文件。客户端请求的配置文件、notBefore 和 notAfter 会传给上游；重试的 new-order 仅在携带它们时才重用待处理订单；上游 CA 不提供的配置文件会以 invalidProfile 拒绝' },
          { label: 'TXT 记录被拒绝 (v2.252)', text: 'DNS 提供商拒绝 TXT 记录时，挑战不会提交到上游：订单、其授权和挑战都会变为 invalid，其其他挑战均不提交，提供商的消息会被记录并保存在订单上。无效或已停用订单的 TXT 记录会被移除' },
          { label: '挑战提交失败 (v2.252)', text: '当上游 CA 拒绝挑战响应（nonce 被拒超过三次、速率限制），或返回 5xx 或无响应且授权未显示挑战已被接收时，订单会连同上游错误变为 invalid，即使 CA 之后完成验证也保持 invalid。其 TXT 记录会被删除（若 CA 可能仍在读取则延迟两分钟，若重启打断了该延迟则在 15 分钟一次的订单清理中删除）；客户端对相同名称的下一个订单会重新验证，若 CA 已验证过这些名称则立即就绪' },
          { label: 'CSR 检查 (v2.252)', text: '在 finalize 时，CSR 必须在其 CN 或 SAN 中恰好列出订单的标识符（RFC 8555 §7.4）：否则在任何内容到达上游 CA 之前，以 badCSR 拒绝' },
          { label: '已停用的授权 (v2.252)', text: '客户端停用了其授权的订单保持 invalid 且不会获得证书，即使同一上游订单上另一个账户的订单已签发（RFC 8555 §7.5.2）' },
          { label: '未知 URL (v2.252)', text: '/acme 或 /acme/proxy 下没有路由处理的 URL 或方法，会得到指向目录的 malformed 问题文档；若该 URL 支持其他方法，则返回带 Allow 的 405，例如对仅支持 POST 的资源发起 GET（RFC 8555 §6.3）' },
          { label: '挑战读取 (v2.252)', text: '代理通过其授权读取挑战，绝不对挑战使用 POST-as-GET，因为在某些 CA 上这会在 TXT 记录存在之前就启动验证。代理目录不提供密钥轮换' },
        ]
      },
      {
        title: 'ACME 代理的 DNS UPDATE (RFC 2136)',
        items: [
          { label: '功能', text: '客户端使用自己的标准 rfc2136 求解器（certbot、lego、cert-manager、acme.sh、win-acme、Posh-ACME），并指向 UCM。UCM 仍然通过自己的 DNS 提供商创建 TXT 记录' },
          { label: '密钥', text: '在“证书颁发机构 (CA)”中为每个代理账户创建密钥。密钥可以关联 EAB 凭据：关联后，它只对使用该凭据注册的 ACME 账户的订单有效。UCM 只显示一次密文' },
          { label: '接受的更改', text: 'UCM 只接受 _acme-challenge 下的 TXT 记录，且值必须与它为订单预期的值相同。其他更改会被拒绝。对删除请求，它总是回复 NOERROR' },
          { label: '端口和网络', text: '在 ACME 代理部分设置监听端口（0 表示禁用，范围 1024 到 65535，需要重启）。只在内部网络中使用。要使用端口 53，请在 Docker 或 Kubernetes 中，或用防火墙重定向，把它映射到该端口' },
          { label: '算法', text: 'hmac-sha256、hmac-sha384 和 hmac-sha512。UCM 会拒绝 md5 和 sha1（许多客户端的默认值）：请在每个客户端中设置算法。cert-manager 不支持 sha384，win-acme 对它的计算有误' },
          { label: '区域发现 (SOA)', text: '客户端通过请求 SOA 记录来查找区域，UCM 会回答。win-acme 则发送测试更新，并且总是使用端口 53' },
          { label: '客户端的 DNS 检查', text: '有些客户端会先在公共 DNS 中检查 TXT 记录，然后才继续（lego、cert-manager、acme.sh）。它们需要能看到公共区域的解析器，或者设置等待时间：--dns.propagation-wait (lego)、--dnssleep (acme.sh)、--dns01-recursive-nameservers (cert-manager)' },
        ]
      },
      {
        title: 'EAB 凭据(服务器端)',
        content: '当 UCM 作为 ACME 服务器时,External Account Binding(RFC 8555 §7.3.4)允许在客户端注册账户之前要求预先发行的凭据:',
        items: [
          { label: '签发', text: '从 ACME → EAB Credentials 生成新的 kid + HMAC 密钥对' },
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
        title: '自定义 DNS 解析器(DNS-01)',
        items: [
          { label: '模式', text: 'ACME → Let\'s Encrypt → DNS-01 解析器：自动（依次为列出的解析器、权威服务器、公共解析器、系统解析器）、仅系统解析器或仅列出的解析器。受限模式从不查询公共解析器，适用于屏蔽公共解析器的网络' },
          { label: '分裂视图', text: '当权威服务器在内部但公网视图被其他地方缓存时有用' },
          { label: '过时记录', text: '在快速自动续期期间避免公共解析器缓存' },
          { label: 'host:port 条目', text: '以逗号分隔的 IP，可带端口（127.0.0.1:5353、[2001:db8::53]:5300），每个解析器使用各自的端口：例如仅监听环回的 BIND 或使用备用端口的 dnsmasq' },
        ]
      },
      {
        title: '在内部 / 私有 IP 上的 ACME',
        content: 'HTTP-01 和 TLS-ALPN-01 验证对 RFC1918、loopback、.lan / .local / .corp 目标开箱即用，UCM 的主要部署模式。',
        items: [
          { label: '开关', text: 'ACME → ACME服务器 → 允许私有和内部地址(默认:开启)' },
          { label: '开关', text: '客户端设置 → 允许回环 ACME CA，用于托管在 127.0.0.1 上的 CA（默认：关闭）；它同样适用于连接测试、CA 账号的创建和注册，以及设置中的目录 URL 和代理上游 URL' },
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
          '4. 仅当以上步骤均未选定 CA 时：第一个能够签名的 CA（拥有私钥、在线、未吊销）',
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
          { label: '启用', text: 'ACME → 本地 ACME → 持久 DNS 验证 (dns-persist-01)' },
          { label: '通配符 / 子域名', text: '追加 policy=wildcard 可同时授权通配符证书及已验证名称的子域名' },
          { label: 'persistUntil', text: '可选的 persistUntil=<unix timestamp> 会在该时间之后阻止新的验证' },
          { label: '安全', text: '只要记录存在，账户密钥即拥有签发能力，删除 TXT 记录即可撤销' },
        ]
      }
    ],
    tips: [
      'ACME 目录 URL：https://your-server:port/acme/directory',
      '使用自定义目录 URL 连接到 ZeroSSL、HARICA 或任何 RFC 8555 CA',
      'EAB 凭据（密钥 ID + HMAC 密钥）由您的 CA 在注册时提供',
      '当 UCM 是 ACME 服务器时，在 ACME → EAB Credentials 中签发您自己的 EAB 凭据',
      '对于 Kubernetes/cert-manager：参见 examples/kubernetes/cert-manager/ 中的参考清单',
      'ECDSA P-256 密钥提供与 RSA-2048 等效的安全性，但体积更小',
      '使用本地域名为不同的内部域名分配不同的 CA',
      '签发 CA 必须能够签名：拥有私钥、在线且未吊销',
      '通配符域名 (*.example.com) 需要 DNS-01 验证',
      '每个 CA 账户保留自己的上游注册：将代理切换到另一个账户时使用该账户的注册',
      '在 certbot 中使用代理 URL：certbot certonly --server https://your-server:port/acme/proxy/directory',
    ],
    warnings: [
      '域名验证是必需的：您的服务器必须可达或已配置 DNS',
      '更改账户密钥类型需要重新注册 ACME 账户',
    ],
  },
  helpGuides: {
    title: 'ACME',
    content: `
## 概述

UCM 支持两种 ACME（自动化证书管理环境）模式：

- **ACME 客户端**: 从任何符合 RFC 8555 的 CA 获取证书（Let's Encrypt、ZeroSSL、HARICA 或自定义）
- **本地 ACME 服务器**: 内置 ACME 服务器，用于内部 PKI 自动化，支持多 CA

## ACME 客户端

### 客户端设置
管理您的 ACME 客户端配置：
- **环境**: 测试（staging）或生产（正式证书）
- **联系邮箱**: 账户注册时必填
- **自动续期**: 在证书到期前自动续期
- **证书密钥类型**: RSA-2048、RSA-4096、ECDSA P-256、ECDSA P-384、Brainpool P-256 或 P-384、ML-DSA-44、ML-DSA-65 或 ML-DSA-87。不含 ML-DSA 的构建中不提供 ML-DSA，FIPS 模块不批准它时 FIPS 模式下也不提供。已配置但本实例无法生成的类型会使订单失败，而不是回退到 RSA-2048
- **账户密钥算法**: ES256、ES384 或 RS256 用于 ACME 账户签名
- **原地续期** (v2.251)：续期保留证书的 id 和 refid，因此其 HTTPS 绑定、部署绑定和 Webhook 会随之更新
- **续期失败** (v2.251)：订单列表显示失败次数和最后一次错误；计划续期失败 5 次后，订单每天重试一次。选中订单的**自动续期**开关可停止或恢复其续期
- **订单列表** (v2.251)：加载全部订单，每次四页；重试后仍缺失的页会提示列表不完整
- **已泄露的密钥** (v2.251)：因泄露而吊销的密钥会在请求时以及任何续期创建订单之前被拒绝 (409)
- **CA 处的吊销**：通过 ACME 获取的证书（由 ACME 客户端获取，或由代理在 UCM 持有的上游账户下获取）也会在该 CA 处吊销，无论是单独吊销、批量吊销、通过已批准的请求、作为用户证书、随其所属的注册或用户一并吊销、作为成对证书的关联成员，还是通过其密钥在 UCM 自己的 ACME 服务器上吊销。如果 CA 未确认，该吊销会保持待处理状态，并由续期任务再次发送，直到 CA 确认或证书过期；挂起仅保留在 UCM 中，因为 ACME 没有挂起。如果 UCM 没有任何账户可以代为吊销，则吊销仅在本地生效，并会有警告提示直接在该 CA 处吊销。当原因为 keyCompromise、affiliationChanged、superseded、cessationOfOperation 或 privilegeWithdrawn 时会发送该原因。

### 自定义 ACME 服务器
使用任何符合 RFC 8555 的 CA，不仅限于 Let's Encrypt：

| CA 提供商 | 目录 URL |
|---|---|
| **Let's Encrypt** | *（默认，留空）* |
| **ZeroSSL** | \`https://acme.zerossl.com/v2/DV90\` |
| **HARICA** | \`https://acme-v02.harica.gr/acme/<token>/directory\` |
| **Google Trust** | \`https://dv.acme-v02.api.pki.goog/directory\` |

将 CA 的目录 URL 设置为其在**证书颁发机构 (CA)**中账户的 **ACME目录URL**。

### 证书颁发机构 (CA)
管理 UCM 注册的所有外部 CA 账户：

- **每个 CA 允许多个账户**：多个账户可共享相同的目录 URL（例如两个使用不同联系邮箱的 Let's Encrypt 账户用于管理分离，配合 dns-persist-01 很有用）。账户行本身是身份标识，而非 URL。
- **目录 URL 留空**：默认为 Let's Encrypt 生产环境。
- **默认账户**：当请求未选择账户时使用；基于 URL 的查找解析到默认账户。
- **导入**：创建时导入现有账户的私钥：接受 PKCS#8、SEC1/X9.62（\`BEGIN EC PRIVATE KEY\`）和 PKCS#1（\`BEGIN RSA PRIVATE KEY\`）封装；算法从私钥自动推导。
- **专用代理端点**：每个账户可以使用自己的 slug 公开 \`/acme/proxy/<slug>/directory\`。

### 外部账户绑定（EAB）
某些 CA 需要 EAB 凭据将您的 ACME 账户与 CA 上的现有账户关联：

1. 在 CA 的门户网站注册以获取 **EAB 密钥 ID** 和 **HMAC 密钥**
2. 在**证书颁发机构 (CA)**中的 CA 账户上输入这两个值（**EAB密钥ID**、**EAB HMAC密钥**）
3. HMAC 密钥是 base64url 编码的（由 CA 提供）

> 💡 ZeroSSL、HARICA、Google Trust Services 和大多数企业 CA 都需要 EAB。

### ECDSA 与 RSA 密钥对比

| 密钥类型 | 大小 | 安全性 | 性能 |
|---|---|---|---|
| **RSA-2048** | 2048 位 | 标准 | 基准 |
| **RSA-4096** | 4096 位 | 更高 | 更慢 |
| **ECDSA P-256** | 256 位 | ≈ RSA-3072 | 快得多 |
| **ECDSA P-384** | 384 位 | ≈ RSA-7680 | 更快 |

ECDSA 密钥推荐用于现代部署：更小、更快且同样安全。

### 密钥来源
申请证书时，选择私钥的来源：

- **生成新密钥** *(默认)*: UCM 为每个订单创建全新密钥对
- **续期时重用密钥**: 在多次续期间保持同一私钥（DANE/TLSA 记录和密钥固定所必需）；首次签发生成密钥，续期时重新加载
- **提供外部 CSR**: 粘贴在外部生成的 PEM CSR；UCM 在 finalize 时提交，私钥永不进入 UCM。CSR 的域名必须与订单标识符完全一致

在 FIPS 模式下，当 FIPS 不认可源证书的密钥（包括 ML-DSA）时，拒绝重用该密钥。

### 预检（试运行）
在申请表单上**运行预检**，可针对 Let's Encrypt **staging** 目录验证整个请求，而不消耗生产环境速率限制：

- 检查域名语法、联系邮箱、ACME 账户 / EAB 以及 CA 连通性
- **完整**模式创建 staging 订单并预览需发布的确切 \`_acme-challenge\` TXT 记录
- **仅验证**模式只检查配置与连通性，不创建订单
- 可选：添加记录后验证 DNS TXT 传播情况

> 💡 自定义 CA 没有 staging 端点: 此时预检仅验证配置与连通性。

### DNS 提供商
配置 DNS-01 挑战提供商以进行域名验证。支持的提供商包括：
- Cloudflare
- AWS Route 53
- Azure DNS
- Google Cloud DNS
- DigitalOcean
- OVH
- Tencent Cloud DNSPod
- Plesk（XML API）：对于自签名面板可关闭 **Verify TLS Certificate**，并可添加 DNS 传播延迟
- 等等

每个提供商需要特定于该 DNS 服务的 API 凭据。

清理只移除其订单的 TXT 值，因此其他订单，或共用该名称的通配符和根域名，会保留各自的值；DuckDNS、Hurricane Electric 和 FreeDNS 每个名称只保留一个值，因此仅当没有其他进行中的订单使用该名称时才会清除，并拒绝同时包含域名及其通配符的订单 (v2.252)。Vercel 可为团队所拥有的域名填写可选的 **Team ID**，RcodeZero 需要具有区域读写权限的令牌。已被使用的提供商名称会被拒绝 (v2.251)。RFC 2136 提供商接受主机名作为 DNS 服务器，并对其内部的名称使用已填写的**区域**；否则区域取自所配置服务器返回的 SOA (v2.252)。

#### 自定义命令提供商
对于没有原生驱动的 DNS 服务，**自定义命令**提供商运行主机管理员安装的钩子来创建或删除 TXT 记录。记录详情通过环境变量传递：

- \`DOMAIN\`: 正在验证的基础域名
- \`RECORD_NAME\`: 完整的 TXT 记录名（\`_acme-challenge.example.com\`）
- \`RECORD_VALUE\`: TXT 内容（质询摘要）
- \`TTL\`: 记录 TTL（秒）
- \`ACTION\`: \`create\` 或 \`delete\`

命令以 \`/etc/ucm/dns-hooks\` 中某个**钩子的名称**开头（文件名，不含路径），后跟其参数。该目录和钩子必须属于 root，且其他任何账户都不能写入；指向目录之外的链接会被拒绝，因此持有 ACME 权限永远无法决定运行什么。钩子不经过 shell 运行（无管道或变量展开），并在可配置的超时后被终止（5-300 秒，默认 60）。可使用一个小的包装脚本对接任何外部 DNS 工具。**Working directory** 可由任何编辑该提供商的人自由设置，并成为钩子的当前目录：运行相对路径或 \`python3 -m\` 的钩子会从该目录加载代码，因此请在钩子中使用绝对路径。在 HA 模式下，订单可能在任意节点上运行：请在每个节点上安装该钩子。

### 自定义 DNS 解析器
**DNS-01 解析器**用于选择 UCM 在何处查询 \`_acme-challenge\` TXT 记录：**自动**（依次为列出的解析器、区域的权威服务器、公共解析器、系统解析器）、**仅系统解析器**或**仅列出的解析器**。受限模式从不查询公共解析器，适用于屏蔽公共解析器的网络。条目以逗号分隔，为 IP 加可选端口，例如 \`127.0.0.1:5353\` 或 \`[2001:db8::53]:5300\`。

### HTTP-01 挑战
UCM 在 HTTP 协议端口（默认 8080）的 \`/.well-known/acme-challenge/<token>\` 下提供其待处理订单的 challenge 文件。CA 会在域名的 80 端口获取该文件，因此请从反向代理将该路径转发到 UCM，或将 UCM 绑定到 80 端口。**验证挑战**会先获取该文件，若未提供则不提交；**强制验证**则仍然提交。HTTP-01 订单会自动续期。

### 域名
将域名映射到 DNS 提供商。当为域名请求证书时，UCM 使用映射的提供商创建 DNS-01 挑战记录。

1. 点击**添加域名**
2. 输入域名（例如 \`example.com\` 或 \`*.example.com\`）
3. 选择 DNS 提供商
4. 点击**保存**

> 💡 通配符证书（\`*.example.com\`）需要 DNS-01 验证。


## ACME代理模式

ACME代理允许内部客户端通过UCM从公共CA（Let's Encrypt、ZeroSSL等）请求证书，无需直接访问互联网。UCM作为中间人，管理DNS-01挑战并将请求转发到上游CA。

### 何时使用代理模式
- 无法直接访问互联网的内部服务器
- 通过UCM配置的DNS提供商集中处理DNS-01挑战
- 审计和跟踪所有公共证书的签发

### 设置对话框
ACME 客户端任一视图中的**设置代理**分四步设置代理；每一步在点击**下一步**时保存，因此关闭会保留已保存的内容：
1. **DNS 提供商**：现有的提供商，或新建一个，先创建再测试
2. **域名**：每个新区域先用该提供商测试，再添加
3. **上游 CA 账户**：现有账户，或按预设新建（Let's Encrypt、ZeroSSL、Google Trust Services、HARICA 或其他 CA），经测试后向该 CA 注册并放到代理上
4. **客户端**：代理目录 URL 以及可复制的 certbot、acme.sh 和 Traefik 配置

### 配置
1. 打开 **ACME**，视图 **客户端设置**
2. 滚动到 **ACME代理** 部分
3. 在 **证书颁发机构 (CA)** 中选择 **上游 CA 账户**（Let's Encrypt、Actalis、ZeroSSL、自定义 URL、EAB）
4. 点击 **测试连接** 验证与上游 CA 的连接
5. 如需要，注册上游账户（邮箱 + **注册账户**）
6. 若尚未注册，UCM 在首次代理请求时自动注册

### 专用代理路径（多 CA）
每个外部 CA 账户可暴露自己的 ACME 代理端点：

1. 打开 **上游 CA** 视图
2. 编辑或创建 CA 账户
3. 启用 **通过 ACME 代理暴露**
4. 设置唯一的 **代理路径 (slug)**: 如 \`actalis-production\`、\`letsencrypt-staging\`
5. 保存: URL 显示在代理部分和账户卡片上

客户端使用：
\`\`\`
https://your-ucm-server:8443/acme/proxy/<slug>/directory
\`\`\`

遗留默认路径（代理设置中所选账户）：
\`\`\`
https://your-ucm-server:8443/acme/proxy/directory
\`\`\`

保留 slug（不可用）：\`directory\`、\`new-order\`、\`challenge\`、\`acct\` 等

### 账户管理
- **账户状态标记** 显示UCM是否已在上游CA注册
- 每个 CA 账户保留自己的上游注册：切换上游账户时使用该账户的注册，必要时在首次代理请求时注册
- 如需手动清除凭据，使用 **重置账户** 按钮
- **测试连接** 检查上游目录是否可达以及是否需要EAB

### 清理被替换的证书
每次代理续期都会向清单导入一张新证书，被替换的证书会随时间累积。**清理被替换的证书**开关（代理设置）可自动清理：当代理订单 finalize 时，之前由代理订单为**完全相同域名集合**导入的证书将被删除。

- **已吊销证书始终保留**：吊销记录保持完整
- 非通过代理签发的证书绝不受影响
- 默认关闭

### 使用代理
将内部 ACME 客户端指向目标 CA 的代理目录。

**按 slug 的 URL**（多 CA 时推荐）：
\`\`\`
https://your-ucm-server:8443/acme/proxy/<slug>/directory
\`\`\`

**默认 URL**（代理设置中所选账户）：
\`\`\`
https://your-ucm-server:8443/acme/proxy/directory
\`\`\`

certbot 示例（替换 \`<slug>\`）：
\`\`\`
certbot certonly \\
  --server https://your-ucm-server:8443/acme/proxy/<slug>/directory \\
  --preferred-challenges dns-01 \\
  --authenticator manual \\
  --manual-auth-hook /bin/true \\
  --manual-cleanup-hook /bin/true \\
  --non-interactive --agree-tos -m you@example.com \\
  -d subdomain.example.com
\`\`\`

> 💡 上游 CA 账户的 EAB 凭据与客户端 EAB 不同：用于 UCM 向上游 CA 认证，而不是客户端向 UCM 认证。请在**证书颁发机构 (CA)**中的该账户上设置它们。

> ⚠ 前提：域名须在 ACME Domains 中配置 DNS 提供商。代理仅支持 dns-01。

> ⚠ 避免对同一 FQDN 并发请求（Certbot + UCM 界面）：第二条 TXT 记录可能覆盖第一条。

上游 CA 的错误会连同其 ACME 类型、状态和 Retry-After 一并送达客户端（速率限制是 429 \`rateLimited\`，而不是代理故障）。profile、\`notBefore\` 和 \`notAfter\` 会传递给上游；上游 CA 未列出的 profile 会以 \`invalidProfile\` 拒绝。DNS 提供商拒绝 TXT 记录时，质询不会提交给上游，订单会变为无效，提供商的消息记录在日志中。当上游 CA 拒绝质询响应，或返回 5xx 或没有响应而授权中看不到质询已被接受时，订单同样会永久变为无效并附上游错误，其 TXT 记录会被删除，因此客户端的下一个订单会重新验证。未恰好列出订单标识符的 CSR 会在到达上游 CA 之前以 \`badCSR\` 拒绝 (v2.252)。

> ℹ️ 自签名 HTTPS（实验环境）请为 Certbot 添加 \`--no-verify-ssl\`。

### DNS UPDATE (RFC 2136)
只能使用标准 rfc2136 求解器的客户端也可以使用 ACME 代理。它们把 DNS 更新发送给 UCM，UCM 用自己的 DNS 提供商创建 TXT 记录。

#### 设置
1. 在 CA 账户上启用 **通过 ACME 代理暴露**，并设置代理路径（见上文）
2. 在 **ACME 代理** 部分设置 **DNS UPDATE 监听端口**（0 表示禁用，范围 1024 到 65535）。重启 UCM 使其生效
3. 只让内部网络可以访问该端口。要使用端口 53，请在 Docker 或 Kubernetes 中，或用防火墙重定向，把它映射到监听器
4. 在 CA 账户卡片上，点击 **DNS UPDATE 密钥 (RFC 2136)**，然后点击 **新建密钥**
5. 选择算法（默认是 hmac-sha256），需要时再选择 EAB 凭据
6. 复制密文和适合你的客户端的配置示例。UCM 只显示一次密文

#### UCM 接受什么
- 只接受 \`_acme-challenge\` 下的 TXT 记录，且值与 UCM 为订单预期的值相同
- 对删除请求，UCM 总是回复 NOERROR
- 密钥只对它所属的代理账户有效。如果关联了 EAB，它只对使用该凭据注册的 ACME 账户的订单有效
- 吊销密钥可使其立即失效。删除已吊销的密钥可将其移除

#### 客户端说明
- **算法**：UCM 会拒绝许多客户端的默认值 (HMAC-MD5、hmac-sha1)。请在每个客户端中设置 hmac-sha256（或 sha512）
- **certbot**：\`dns_rfc2136_server\` 必须是 IP 地址。设置 \`dns_rfc2136_algorithm = HMAC-SHA256\`
- **lego**：设置 \`DNSUPDATE_TSIG_ALGORITHM\`。默认值是 hmac-sha1。如果 lego 看不到公共区域，请使用 \`--dns.propagation-wait\`
- **cert-manager**：只支持 HMACSHA256 和 HMACSHA512，不支持 sha384。它通过自己的递归解析器查找区域：请把 \`--dns01-recursive-nameservers\` 设置为能看到公共区域的解析器
- **acme.sh**：使用 \`dns_nsupdate\`，并让 \`NSUPDATE_KEY\` 指向 BIND 密钥文件。如果公共 DNS 检查失败，请使用 \`--dnssleep\`
- **win-acme**：总是把更新发送到端口 53（\`--serverport\` 被用作超时），所以请把端口 53 映射到 UCM 监听器。它对 hmac-sha384 的计算有误：请使用 sha256
- **Posh-ACME**：\`DDNSNameserver\` 为必填。没有它，nsupdate 会把更新发送到区域的 MNAME，端口 53

示例 (acme.sh)：
\`\`\`
export NSUPDATE_SERVER="ucm.example.com"
export NSUPDATE_SERVER_PORT="8053"
export NSUPDATE_KEY="/etc/ucm-tsig.key"
acme.sh --issue --dns dns_nsupdate --server https://ucm.example.com/acme/proxy/<slug>/directory -d www.example.com --dnssleep 30
\`\`\`

> ⚠ 只在内部网络中使用该监听器。不要把它发布到互联网上。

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
4. **第一个可用**: 仅当以上步骤均未选定 CA 时，第一个能够签名的 CA（拥有私钥、在线、未吊销）

由域名映射或默认值选定的 CA 若无法签名（已删除、无私钥、离线或已吊销），订单将被拒绝：不会改由其他 CA 签名。

### EAB 凭据（服务器端）
当 UCM 作为 ACME 服务器（或代理）时，可以要求 **External Account Binding**：客户端必须出示预先签发的 kid + HMAC 密钥才能注册账户。在 **ACME → EAB Credentials** 中签发和撤销凭据。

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
客户端使用其账户密钥或证书自身的密钥吊销，且发送的证书必须与存储的证书逐字节一致：仅凭序列号永远不够。持有此 ACME 服务器所签发证书的每个名称和 IP 地址的有效且未过期授权的账户，无论由谁下单，也可以吊销它；由自动批准授予的授权不计入。只有 RSA 或 EC P-256、P-384、P-521 密钥可以签署 ACME 请求，因此 ML-DSA、EdDSA 或 Brainpool 证书需使用下单的账户吊销；UCM 会在拒绝信息中说明这一点。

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
1. 在 **ACME → 本地 ACME → 持久 DNS 验证** 中启用（默认关闭）。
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
