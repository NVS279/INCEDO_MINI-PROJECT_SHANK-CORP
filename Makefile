all:
	@python scripts/tasks.py --help

%:
	@python scripts/tasks.py $@ $(ARGS)
