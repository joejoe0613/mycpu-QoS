.DEFAULT_GOAL := run
.PHONY: run sweep smoke budget integrated check-pins

run sweep smoke budget integrated check-pins:
	bash ./run_ref.sh $@

.PHONY: diff diff-quick
diff diff-quick: check-pins
	cd ../../.. && sbt -batch "soc/Test/runMain mycpu.soc.qos.EmitBudgetGate $(abspath ../../../build/qos/budget)"
	cd ../../.. && bash tools/qos/budget/compare.sh $(if $(filter diff,$@),full,quick)
