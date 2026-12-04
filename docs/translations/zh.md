# 中文（简体，zh）

适用范围：界面文案 `frontend/src/i18n/locales/zh.json`，以及内置帮助
`frontend/src/data/help/zh/<page>.js`。所有语言共用的规则见
[TRANSLATIONS.md](../TRANSLATIONS.md)。

## 句式

- **汉字与拉丁字母或数字之间加一个空格**：`ACME 协议`、`RSA 2048`、`共 3 张证书`。
  全角标点两侧、行首行尾、以及会被替换成中文的占位符两侧不加空格。
- **中文句子内一律全角标点**：`，。：；？！`。英文里用破折号的位置，中文用冒号：
  `使用强密码：恢复备份时需要它`。
- **括号一律用半角**，括号前留一个空格：`通用名称 (CN)`、`名称 (可选)`。括号内照中文习惯
  书写，中文并列仍用顿号：`(无私钥、已离线、已吊销)`。
- **引号用 `“ ”`**，与英文文件一致，不用 `「 」`。
- **第二人称统一用「您」**。
- **标签要短**：按钮不超过约 6 个字，表头不超过约 8 个字，字段标签不超过约 10 个字；
  更长的内容写进字段下方的提示。
- **不照搬英文句法**：英文的「A, then B」、`by X: a; b` 和 `进行 + 名词` 的写法，
  译成中文会像机器写的。动作直接用动词，顺序用中文的并列或分句表达：
  - `What needs your action today, then the state of automation, of the hierarchy and of
    compliance.` → 「今天要处理的事项，以及自动化、层级与合规的状态。」，不写
    「……，然后是……的状态」。
  - `By urgency: critical items first, then by due date; what only needs watching comes
    last.` → 「按紧急程度排：严重项在前，其余按到期日；只需留意的放在最后。」
  - 写「备份当前数据库」，不写「对当前数据库进行备份」；写「在该服务上测试」，不写
    「针对该服务进行测试」。
- **句号用于成句，不用于标签**：按钮、菜单项、表头不带句号；提示与空态文案保留句号。
- **证书的量词是「张」**：`{{count}} 张证书`，依据 GB/T 20518-2018 §3.4
  （「对于该 CA 所颁发的每一张证书」）。CA 用「个」。
- **DN 示例保留 ASCII 分隔符**：`CN=张三,OU=用户,DC=corp,DC=local`。

## 术语表

第二列是界面实际用词，第三列是依据。

`industry` 表示没有标准或厂商文档固定写法，按业界惯例处理。

| 英文 | 中文 | 依据 |
|---|---|---|
| certificate authority (CA) | 证书颁发机构 | Microsoft Learn（简体）；GB/T 20518-2018 §3.5 作「证书认证机构」 |
| registration authority (RA) | 注册机构 | CFCA CPS 第六版 §1.3.2 |
| issuer | 颁发者 | GB/T 20518-2018 §5.2.3.4；CFCA CPS §7.1.5 |
| subject | 主体 | GB/T 20518-2018 §5.2.3.6（`主体 Subject`）；CFCA CPS §7.1.1 |
| subject alternative name | 主体备用名称 | CFCA CPS §7.1.9.9 作「主体替换名称」；「备用名称」是业界通用写法 |
| subject key identifier | 主体密钥标识符 | GB/T 20518-2018 附录 B；CFCA CPS §7.1.9.2 |
| authority key identifier | 颁发机构密钥标识符 | GB/T 20518-2018 §5.3.4.1；CFCA CPS §7.1.9.1 |
| key usage | 密钥用法 | GB/T 20518-2018 §5.2.4；CFCA CPS §7.1.9.6 |
| extended key usage | 扩展密钥用法 | CFCA CPS §7.1.9.7 |
| certificate policies | 证书策略 | CFCA CPS §7.1.9.3 |
| name constraints | 名称约束 | RFC 5280 §4.2.1.11 的中文表述；GB/T 20518-2018 的扩展表作「名称限制」 |
| basic constraints | 基本约束 | CFCA CPS §7.1.9.5 作「基本限制」 |
| CRL distribution point | CRL 分发点 | GB/T 20518-2018 §3.6 |
| authority information access | 颁发机构信息访问 | Microsoft Learn（简体）：`颁发机构信息访问（AIA）扩展`；GB/T 20518-2018 附录作「机构信息访问」 |
| certificate revocation list (CRL) | 证书吊销列表 | Microsoft Learn（简体）；GB/T 20518-2018 §3.3 作「证书撤销列表」 |
| serial number | 序列号 | GB/T 20518-2018 §3.4 |
| validity | 有效期 | CFCA CPS §7.1.6 |
| end entity | 终端实体 | LD/T 02.3-2022 §3.3 |
| relying party | 依赖方 | CFCA CPS §1.6 |
| trust store | 信任存储 | industry |
| certificate signing request (CSR) | CSR | industry；不译 |
| OCSP responder | OCSP 响应器 | industry |
| time-stamping authority (TSA) | TSA | industry；不译 |
| revoke, revocation | 吊销 | Microsoft Learn（简体）；GB/T 20518-2018 作「撤销」 |
| renew, renewal | 续期 | industry |
| digest | 摘要 | industry；GB/T 32905 把 SM3 称为「杂凑算法」 |
| challenge（ACME、SCEP） | 挑战 | industry |
| two-factor authentication | 双因素认证 | industry |
| identity provider | 身份提供商 | industry |

## 备注

**两组容易混的词**

- **吊销**是证书的状态；**撤销**是撤回操作者做过的动作（`此操作不可撤销`）。
- **停用**是账户、密钥、模板这类对象不再使用；**禁用**是设置项被关掉。

**与国标不同的地方**

以下都是有意为之，写下来是为了防止后来者按标准「改回去」。改这些属于维护者决定，
不是翻译修正。

- **证书吊销列表**，而不是 GB/T 20518-2018 §3.3 的「证书撤销列表」。微软文档用
  「吊销」，而「撤销」已用于上面那个含义。
- **证书颁发机构**，而不是标准的「证书认证机构」。微软文档用「证书颁发机构」，
  缩写 CA 两者一致。
- **主体备用名称**，而不是 CFCA CPS 的「主体替换名称」，后者更长、用得也少。
- **基本约束**，而不是 CFCA CPS 的「基本限制」，Active Directory 显示的是「基本约束」。
- **摘要**，而不是「杂凑」：标准命名的是算法族，界面命名的是签名中的那个字段。
- **颁发机构信息访问**，而不是标准的「机构信息访问」，后者没说清是哪个机构。
