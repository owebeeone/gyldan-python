cmake_minimum_required(VERSION 3.25)
# Transport/test bridge for the existing GCI runner. No extension is compiled;
# ordinary pip installation of the object layer needs no CMake or compiler.
project(gyldan_python_checks LANGUAGES CXX)
find_package(Python3 3.12 REQUIRED COMPONENTS Interpreter)
enable_testing()
add_test(NAME installed-python-objects-and-conformance
    COMMAND "${Python3_EXECUTABLE}" "${CMAKE_CURRENT_SOURCE_DIR}/tools/check.py"
            "${CMAKE_CURRENT_BINARY_DIR}/python-checks")
set_tests_properties(installed-python-objects-and-conformance PROPERTIES TIMEOUT 900)
install(FILES README.md DESTINATION share/gyldan-python)
