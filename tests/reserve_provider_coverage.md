# Provider Reserve default checks

Run `python3 -m unittest discover -s tests -p test_reserve_provider_defaults.py -v` from the repository root. `test_generated_configs_disable_reserve` invokes the real sourced writers in separate temporary homes for Qwen, OpenRouter and NVIDIA. It expects `features.luna_reserve_auto_switch = false` in each `config.toml` and Qwen's separate profile; approval/sandbox/model/multi_agent defaults remain valid. No GUI, model turns or native installation runs.

The changed content is static TOML template data. No new command parser, operand validation or numeric/domain path is added. Existing provider-library checks cover retained template and wrapper behavior.
