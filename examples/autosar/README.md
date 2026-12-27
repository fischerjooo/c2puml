# AUTOSAR Classic crypto stack

[Open the example in Studio](https://fischerjooo.github.io/c2puml/playground/?example=autosar)
and select a **Profile** above the preview. Studio parses the C files, runs
c2puml and renders the diagrams locally. To run the C program itself, use
the host build below.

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

## Change a diagram

| Studio profile | What to try |
| --- | --- |
| [architecture](https://fischerjooo.github.io/c2puml/playground/?example=autosar) | Change `CRYIF_CHANNEL_HASH` in [CryIf.h](CryIf/CryIf.h) and watch the route label update. |
| [dependencies](https://fischerjooo.github.io/c2puml/playground/?example=autosar&profile=dependencies) | Follow the three public headers to [Std_Types.h](Shared/Std_Types.h) and [Platform_Types.h](Shared/Platform_Types.h). |
| [types](https://fischerjooo.github.io/c2puml/playground/?example=autosar&profile=types) | Add a field to `Crypto_JobActionType` in [Rte_Csm_Type.h](Shared/Rte_Csm_Type.h). |
| [sequence](https://fischerjooo.github.io/c2puml/playground/?example=autosar&profile=sequence) | Change `CSM_JOB_ASYNC` in [Csm.h](Csm/Csm.h) and compare the submission and callback. |
| [api](https://fischerjooo.github.io/c2puml/playground/?example=autosar&profile=api) | Select one of four header diagrams to inspect parameters, configuration types and the scheduler entry point. |
| [includes](https://fischerjooo.github.io/c2puml/playground/?example=autosar&profile=includes) | Trace each direct project include from the four C files through the shared headers. |

The [architecture template](templates/architecture.puml.j2) selects direct
includes between layers and labels their roles using IDs parsed from the
headers. The [sequence template](templates/sequence.puml.j2) describes one
successful asynchronous scenario. It reads IDs and checks the public function
names, falling back to the default view if a required function disappears.
The order of calls is authored in the template. Use the C test to verify behavior.

## Generate from the command line

From this directory with c2puml installed, run any profile from
[c2puml.yaml](c2puml.yaml), or generate all nine PlantUML files in `output/`.

```sh
for profile in architecture dependencies types sequence api includes; do
  c2puml -c c2puml.yaml --profile "$profile" --diagrams-only
done
```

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
