# AUTOSAR Classic crypto stack

[Open the example in Studio](https://fischerjooo.github.io/c2puml/playground/?studio=1.1.1&example=autosar)
and select a **Profile** above the preview. Studio parses the C files, runs
c2puml and renders the diagrams locally. To run the C program itself, use
the host build below.

## Choose a diagram

Each profile selects a different part of the parsed model. Use **architecture**
for a summary of file dependencies and public operations, **includes** for the
include graph, **api** for individual interfaces, and **types** or
**dependencies** to inspect data structures and shared definitions.

| Studio profile | What to try |
| --- | --- |
| [architecture](https://fischerjooo.github.io/c2puml/playground/?studio=1.1.1&example=autosar) | Comment out the CryIf include in [Csm.c](Csm/Csm.c) and watch the arrow disappear. Undo the edit before compiling. |
| [dependencies](https://fischerjooo.github.io/c2puml/playground/?studio=1.1.1&example=autosar&profile=dependencies) | Follow the three public headers to [Std_Types.h](Shared/Std_Types.h) and [Platform_Types.h](Shared/Platform_Types.h). |
| [types](https://fischerjooo.github.io/c2puml/playground/?studio=1.1.1&example=autosar&profile=types) | Add a field to `Crypto_JobActionType` in [Rte_Csm_Type.h](Shared/Rte_Csm_Type.h). |
| [api](https://fischerjooo.github.io/c2puml/playground/?studio=1.1.1&example=autosar&profile=api) | Select one of four header diagrams to inspect parameters, configuration types and the scheduler entry point. |
| [includes](https://fischerjooo.github.io/c2puml/playground/?studio=1.1.1&example=autosar&profile=includes) | Trace each direct project include from the four C files through the shared headers. |

The [architecture template](templates/modules.puml.j2) formats header
prototypes and direct include edges extracted from the project. A dependency
points to the header named in the include. A declaration or include alone
cannot tell you when a function runs. The C program checks the callback
behavior separately.

## Generate from the command line

From this directory with c2puml installed, run any profile from
[c2puml.yaml](c2puml.yaml), or generate all eight PlantUML files in `output/`.

```sh
for profile in architecture dependencies types api includes; do
  c2puml -c c2puml.yaml --profile "$profile" --diagrams-only
done
```

To see only shorter names in the job view, apply the optional
[transformation file](transformations.yaml) with c2puml 2026.3.0 or later.

```sh
c2puml -c c2puml.yaml --profile types --transform transformations.yaml --stdout
```

Compare `JobAction` with `Crypto_JobActionType` in the original diagram.
The reference from `Job` follows the renamed type. Neither command changes C.

## Follow one hash job

[Demo.c](Demo/Demo.c) supplies the configuration and owns the buffers.
[Csm](Csm/Csm.c) selects synchronous job 10 or asynchronous job 11.
[CryIf](CryIf/CryIf.c) routes channel 20 to driver object 30 and translates
primitive 21 to driver primitive 31. These numbers belong to this example.

[Crypto](Crypto/Crypto.c) uses OpenSSL EVP for SHA-256. A synchronous request
finishes before `Csm_Hash` returns. For an accepted asynchronous request,
the caller keeps the buffers and length alive. The next `Crypto_MainFunction`
tick completes the operation, then notifies CryIf, Csm and `Demo_HashComplete`.
A second request while the driver is busy gets `CRYPTO_E_BUSY`.

## Run the C test

Use a C11 compiler and OpenSSL development headers and libraries, available
as `gcc` and `libssl-dev` on Ubuntu. From this directory run

```sh
gcc -std=c11 -Wall -Wextra -Werror -pedantic \
  -IShared -ICsm -ICryIf -ICrypto -IDemo \
  Csm/Csm.c CryIf/CryIf.c Crypto/Crypto.c Demo/Demo.c \
  -lcrypto -o /tmp/autosar-demo
/tmp/autosar-demo
```

The test checks the SHA-256 digest of `abc`, synchronous and asynchronous
completion, a single callback, invalid job IDs, busy handling and a shorter
output buffer.

## Scope and specification references

This teaching example follows selected **AUTOSAR Classic R26-11** interfaces.
It models a single-threaded host with one unkeyed, single-call service and
one driver object. The handwritten configuration and reduced types omit
generated RTE and ECU integration, diagnostics, optional queues, redirection,
key management, concurrency and hardware access. It makes no AUTOSAR
conformance claim.

- [Crypto Service Manager](https://www.autosar.org/fileadmin/standards/R26-11/CP/AUTOSAR_CP_SWS_CryptoServiceManager.pdf)
  defines `Csm_Hash` (SWS_Csm_00980) and callback notification (SWS_Csm_00970).
  The job points to constant configuration and a mutable action with I/O
  descriptors. There is no Csm queue in this release.
- [Crypto Interface](https://www.autosar.org/fileadmin/standards/R26-11/CP/AUTOSAR_CP_SWS_CryptoInterface.pdf)
  specifies job dispatch (SWS_CryIf_91003) and completion (SWS_CryIf_00109).
  The primitive mapping updates the action and preserves the original
  configuration. Channel routing selects the driver object independently.
- [Crypto Driver](https://www.autosar.org/fileadmin/standards/R26-11/CP/AUTOSAR_CP_SWS_CryptoDriver.pdf)
  describes object-based dispatch (SWS_Crypto_91003) and scheduled processing
  (SWS_Crypto_91012). Here `Demo.c` supplies the scheduler tick.
- [Standard Types](https://www.autosar.org/fileadmin/standards/R26-11/CP/AUTOSAR_CP_SWS_StandardTypes.pdf)
  defines `Std_ReturnType` and the status constants (SWS_Std_00005 and
  SWS_Std_00006). The [Platform Types](https://www.autosar.org/fileadmin/standards/R26-11/CP/AUTOSAR_CP_SWS_PlatformTypes.pdf)
  subset maps `uint8` and `uint32` to the host's fixed-width C types.
