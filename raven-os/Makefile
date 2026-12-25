CC ?= cc
CFLAGS ?= -std=c11 -O2 -Wall -Wextra -Wpedantic -Werror
CPPFLAGS ?= -D_POSIX_C_SOURCE=200809L
BUILD := build
TARGET := $(BUILD)/raven-supervisor
.PHONY: all clean test
all: $(TARGET)
$(BUILD):
	mkdir -p $(BUILD)
$(TARGET): core/raven-supervisor.c | $(BUILD)
	$(CC) $(CPPFLAGS) $(CFLAGS) $< -o $@
clean:
	rm -rf $(BUILD)
test: $(TARGET)
	sh tests/smoke-test.sh
	python3 -B tests/test-supervisor.py
	python3 -B tests/test-initramfs.py
