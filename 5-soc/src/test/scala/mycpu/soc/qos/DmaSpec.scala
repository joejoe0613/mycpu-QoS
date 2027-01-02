// SPDX-License-Identifier: MIT
package mycpu.soc.qos

import org.scalatest.Suites

/** Explicit DMA regression entry point. The four suites are also discovered
  * individually by soc/test, so exclude this wrapper from auto-discovery.
  */
class DmaSpec extends Suites(new DmaPlannerSpec, new DmaEngineSpec, new DmaControlSpec, new DmaIntegrationSpec)
