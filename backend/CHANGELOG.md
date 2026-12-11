# Changelog

## [1.2.0](https://github.com/echohello-dev/wingman/compare/v1.1.0...v1.2.0) (2026-12-11)


### Features

* **api:** add conversation list and detail endpoints with pagination ([#18](https://github.com/echohello-dev/wingman/issues/18)) ([7a67570](https://github.com/echohello-dev/wingman/commit/7a67570726a1c24080d4ed2838c206048cbdb1fb))
* **api:** add paginated document list and detail endpoints ([#22](https://github.com/echohello-dev/wingman/issues/22)) ([8b76f58](https://github.com/echohello-dev/wingman/commit/8b76f58429670e2bc660796343ef2bcbf3a8d380))
* **api:** delete saved documents and owned retrieval chunks ([#56](https://github.com/echohello-dev/wingman/issues/56)) ([1c0a558](https://github.com/echohello-dev/wingman/commit/1c0a558981bdd95cda127e74905e628cdbc138e3))
* **api:** preview retrieved chunks and distances ([#42](https://github.com/echohello-dev/wingman/issues/42)) ([7c40888](https://github.com/echohello-dev/wingman/commit/7c40888bd3868a7b28adc6f275edacc0452668cd))
* **api:** preview the winning operator rule without delivery ([#60](https://github.com/echohello-dev/wingman/issues/60)) ([5c6f5b2](https://github.com/echohello-dev/wingman/commit/5c6f5b298c31ab5c662d416e05605d0260a110a3))
* **api:** retry indexing saved documents without duplicate chunks ([#52](https://github.com/echohello-dev/wingman/issues/52)) ([fcf443f](https://github.com/echohello-dev/wingman/commit/fcf443f1684192b9051ddb82babed4871b49eb8f))
* **api:** search saved conversations by message text ([#65](https://github.com/echohello-dev/wingman/issues/65)) ([acf5290](https://github.com/echohello-dev/wingman/commit/acf529006e4ba116531801027681723296824a5d))
* **api:** search saved documents by title and content ([#48](https://github.com/echohello-dev/wingman/issues/48)) ([472d1f6](https://github.com/echohello-dev/wingman/commit/472d1f6d1c95f42ea446385460c6a4f6c8338337))
* **kubernetes:** add a Helm chart baseline for self-hosted deployments ([#70](https://github.com/echohello-dev/wingman/issues/70)) ([0fbab5e](https://github.com/echohello-dev/wingman/commit/0fbab5e1c9cc7f921376784ab6dfe9a21a55aa1f))
* **logging:** add structured wide-event logging baseline ([#11](https://github.com/echohello-dev/wingman/issues/11)) ([6d8d923](https://github.com/echohello-dev/wingman/commit/6d8d92399ae9e832dea4b7cf653f1d3a98180087))
* **rag:** add optional retrieval distance cutoff ([#30](https://github.com/echohello-dev/wingman/issues/30)) ([cec442a](https://github.com/echohello-dev/wingman/commit/cec442a266e84f4224db558c868d04aa187369b5))
* **rag:** combine a matched operator rule with retrieved context ([#66](https://github.com/echohello-dev/wingman/issues/66)) ([cb072ed](https://github.com/echohello-dev/wingman/commit/cb072ed2f47e8c050509f38c2e8c890750b56168))
* **rules:** add keyword-rule matcher with config loading ([#16](https://github.com/echohello-dev/wingman/issues/16)) ([dc7dfed](https://github.com/echohello-dev/wingman/commit/dc7dfed3fd7690b8c70a6be7a5c787c8b1bae240))
* **rules:** honour operator rules on the Slack submit path ([#20](https://github.com/echohello-dev/wingman/issues/20)) ([e7789f6](https://github.com/echohello-dev/wingman/commit/e7789f63e7a4acada904d0a2c18ebee64769eaa8))
* run Wingman agents on Pi Durable ([#14](https://github.com/echohello-dev/wingman/issues/14)) ([d078bd2](https://github.com/echohello-dev/wingman/commit/d078bd2e6ba32529363b5fa483f59d2dc5af8fda))
* **slack:** record thumbs feedback on answered messages ([#72](https://github.com/echohello-dev/wingman/issues/72)) ([b0205bf](https://github.com/echohello-dev/wingman/commit/b0205bf6a88a38a1e2ae0cda71dac571a24ec42a))


### Bug Fixes

* **api:** include saved roots when indexing Slack threads ([#38](https://github.com/echohello-dev/wingman/issues/38)) ([df3001a](https://github.com/echohello-dev/wingman/commit/df3001a30691c7ec7c1e51d1ce1f2a98da2452d3))
* **api:** keep conversation previews within channel scope ([#34](https://github.com/echohello-dev/wingman/issues/34)) ([1d5344c](https://github.com/echohello-dev/wingman/commit/1d5344cfa879c91baf87a3df49260b85e9aca71b))
* **api:** reject blank document fields before indexing ([#46](https://github.com/echohello-dev/wingman/issues/46)) ([5e381ff](https://github.com/echohello-dev/wingman/commit/5e381ff78e8f334747b65bf98da20d139681e628))
* **backend:** pin local tooling to Python 3.13 ([#88](https://github.com/echohello-dev/wingman/issues/88)) ([bf561c2](https://github.com/echohello-dev/wingman/commit/bf561c2f744e25e44fd087162419caeb279540c4))
* **rag:** allow indexing into an empty Chroma collection ([#28](https://github.com/echohello-dev/wingman/issues/28)) ([26f9f91](https://github.com/echohello-dev/wingman/commit/26f9f9117a56d3fd96eaf4432f57b86605955d8e))
* **rag:** apply channel scope before retrieval limit ([#27](https://github.com/echohello-dev/wingman/issues/27)) ([85e1f8d](https://github.com/echohello-dev/wingman/commit/85e1f8df68e32d22a7eb5f3d4572b06844d3ba53))
* **rag:** make Slack thread re-indexing idempotent ([#36](https://github.com/echohello-dev/wingman/issues/36)) ([f525c9e](https://github.com/echohello-dev/wingman/commit/f525c9e1e31a41b4036b81a2f4565cb9593e5442))
* **rag:** validate chunk settings and stop redundant tail fragments ([#40](https://github.com/echohello-dev/wingman/issues/40)) ([85c83ff](https://github.com/echohello-dev/wingman/commit/85c83ff306fba821839f7dbd0568f5f5a6aef436))
* **slack:** close file upload sessions on write failure ([#118](https://github.com/echohello-dev/wingman/issues/118)) ([3008996](https://github.com/echohello-dev/wingman/commit/300899682972dcb17a8b5cf5313b0ba0bb59f593))
* **slack:** close message sessions on write failure ([#116](https://github.com/echohello-dev/wingman/issues/116)) ([3ab1127](https://github.com/echohello-dev/wingman/commit/3ab1127a8184a998373b389ba7241ba2af769385))
* **slack:** diagnose incomplete thread context ([#128](https://github.com/echohello-dev/wingman/issues/128)) ([e19a2f7](https://github.com/echohello-dev/wingman/commit/e19a2f7eea37f5ab7b18680ef4a28b704a56b16b))
* **slack:** index paginated thread replies ([#126](https://github.com/echohello-dev/wingman/issues/126)) ([3f0b475](https://github.com/echohello-dev/wingman/commit/3f0b4752430cb9201cabcbaf29548b80b73d9b79))
* **slack:** keep DM queue failures in the original thread ([#113](https://github.com/echohello-dev/wingman/issues/113)) ([47aa3da](https://github.com/echohello-dev/wingman/commit/47aa3da6f4173300ad9f426ae49935ae29b8cb00))
* **slack:** preserve questions around Wingman mentions ([#121](https://github.com/echohello-dev/wingman/issues/121)) ([6dcdab9](https://github.com/echohello-dev/wingman/commit/6dcdab93d04447dd45d2cdd205656521d8cb75ea))
* **slack:** prompt for a question on empty mentions ([#123](https://github.com/echohello-dev/wingman/issues/123)) ([7eef8df](https://github.com/echohello-dev/wingman/commit/7eef8dfd16c3ad7eb6947fdc2da0dbe542090bb1))
* **slack:** queue mentions after thread indexing fails ([#132](https://github.com/echohello-dev/wingman/issues/132)) ([1742b92](https://github.com/echohello-dev/wingman/commit/1742b92a8c0c8bc89c4e1f11ebfc6ff42351949f))
* **slack:** scope file acknowledgements to the event channel ([#134](https://github.com/echohello-dev/wingman/issues/134)) ([08c76a6](https://github.com/echohello-dev/wingman/commit/08c76a68d895c5648df7f0b2f694ed789e5a4f34))
* **slack:** stop thread retrieval on repeated cursors ([#130](https://github.com/echohello-dev/wingman/issues/130)) ([9a91568](https://github.com/echohello-dev/wingman/commit/9a915685ab92a0ee4b68f01d38af38eb32a17e22))

## [1.1.0](https://github.com/echohello-dev/wingman/compare/v1.0.0...v1.1.0) (2026-07-24)


### Features

* **bot:** add AI streaming with thinking steps ([3298c02](https://github.com/echohello-dev/wingman/commit/3298c02824a468136bb5e76cdd0126bad951a7de))
* **conversation:** implement conversation memory and history storage ([40cb95f](https://github.com/echohello-dev/wingman/commit/40cb95ff0e1f99e097b2cabcb863fab14193584b))
* enhance VSCode configuration and update Slack message posting ([c7d8e0c](https://github.com/echohello-dev/wingman/commit/c7d8e0cfaefb8f9f7f168e431667d8146262b878))
* **migrations:** add initial schema with conversation memory and related tables ([bd851ff](https://github.com/echohello-dev/wingman/commit/bd851ff65e2afa85ae360bf187f6e9cca8b5e41f))


### Bug Fixes

* **config:** make Slack credentials optional with defaults for testing ([0a6a71a](https://github.com/echohello-dev/wingman/commit/0a6a71aa164ccefc53ae438411e7532c6e511b02))
* update Dockerfiles to match project tooling ([1ef2d4e](https://github.com/echohello-dev/wingman/commit/1ef2d4ecbfb568e885af77def134f3f4657018b1))
* upgrade Python 3.13 and update dependencies for Pydantic 2.x compatibility ([e14d51c](https://github.com/echohello-dev/wingman/commit/e14d51cba53458d87f6b75e2f18ee928cefab44f))
