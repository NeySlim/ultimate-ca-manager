"""Known weak keys for the tests of the CA/Browser Forum mode (#483, BR 6.1.1.3 item 5).

No Debian weak key here: the tests list keys they generate in synthetic lists. ROCA: mod03.txt of
github.com/crocs-muni/roca (MIT), a positive of its own tests; ROCA_P and ROCA_Q are built here as the
affected library built its primes (k * M + 65537^a mod M, M the product of the primes up to 167), to sign
a request with. Close primes: generated here, factored by
Fermat's method in the round their name gives (0 and 99 are within 100 rounds, 100 is not).
"""

ROCA_MODULUS = int(
    '9dcd7420e420c270a68060eb8b5aa7457a9f6648f86fafed2775cc1f79ae962f1e63f1b9e51c55f9ea6fdc7332e9b005'
    '8c9ff2eb1fc89855029cf6aafe21e689feb38ac9ffb12f1ce371bb5d0e9aae64161abce74b4244bf68f1edb4411f756a'
    '097c8929c14740245ea355f8332d1aa36bb50c7dcb4505da8de02e4e53d38f8df06097da7524df0df93db48eac8cc4af'
    '2d3a16257eb2b2adca6ba464e5974fa92550d31b1babf161e7692d00b86e3dd886ecab4abfbe1a8f8cc263ff4af55cdb'
    '45f4249a5193925f5e983d762f0b6800943eb0267b08f42ed311ce1f5c86eacbc8ce4d3cb7a2fee1ef5641423a1cf411'
    '4e5ecf50034a60a412523af9e6f4aa11'
    , 16)

ROCA_P = int(
    'daea496db42fd5e09468f92bffb3fdcd5add9bd8912b00b0affd5cd859e4a61fe797e0147b1012cde72eaf9980f33a34'
    '60812af1492a816b02838fbb1a370eda9f8ea87eabf873dbe089fd25ee0cc9c25e4a4cc2c7742518e03cdf8f1b2d30d8'
    '0a78b5d918a16864d2a76c60a07e718925b8265513490cbee888a106904738ab'
    , 16)
ROCA_Q = int(
    'eb72933a634e1d78bd096d8da5092521b7f5af3b3b9ef04d16514c3b73b9f21add25cf4a8a324d2e61978e184f9c4107'
    '219eb7bea28df00f461f5d49b4a0a8ed052d91bac1893d6c9a065dc8f59cac7c1c41d06528dd16097cbbc436dba52ea5'
    '106d580b80ea4aa6a6380c2661005f594c7781a7cec1325668c662abc3baf323'
    , 16)

CLOSE_P = int(
    'ced4823ac6d0a648f3c6ae3941048e3349e33fe3223fcf1086c8a2da1ecf441793075e8681576e724e9126221e069497'
    '14f6cea7adf0778838ce0f5c38f3a8ded0ca00a259c4b0e03ab623cd9be5718cd3037bb1fc6ef27083605faf0b337f71'
    '01f5180e150b5b57438568ac508d320893c1e0feceda61bfad432ef0879ad47f'
    , 16)
CLOSE_Q_ROUND_0 = int(
    'ced4823ac6d0a648f3c6ae3941048e3349e33fe3223fcf1086c8a2da1ecf441793075e8681576e724e9126221e069497'
    '14f6cea7adf0778838ce0f5c38f3a8ded0ca00a259c4b0e03ab623cd9be5718cd3037bb1fc6ef27083605faf0b337f71'
    '01f5180e150b5b57438568ac508d320893c1e0feceda61bfad432ef0879ad541'
    , 16)
CLOSE_Q_ROUND_99 = int(
    'ced4823ac6d0a648f3c6ae3941048e3349e33fe3223fcf1086c8a2da1ecf441793075e8681576e724e9126221e069497'
    '14f6cea7adf0778838ce0f5c38f3a8f81c87a5a5c04a14d5d019deb35d5b16960e7200712788ca6eea7d24cd76923790'
    'd886f5d6895b3b498e25fa0403c3f17a968af33ac7607aa293729acb52a9ccd9'
    , 16)
CLOSE_Q_ROUND_100 = int(
    'ced4823ac6d0a648f3c6ae3941048e3349e33fe3223fcf1086c8a2da1ecf441793075e8681576e724e9126221e069497'
    '14f6cea7adf0778838ce0f5c38f3a8f83d2748f79ff9ec755eb64066051f08e4c021327ce8ccb3601493e4d1df92815e'
    'cc39d3adcf9e5de6fbcefc5f654420b113053a0a448b0d8b21accd2dbff8c435'
    , 16)
