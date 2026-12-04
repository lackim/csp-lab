cmake_minimum_required(VERSION 3.20)
project(csp_lab C)
if(CMAKE_CURRENT_SOURCE_DIR STREQUAL CMAKE_CURRENT_BINARY_DIR)
  message(FATAL_ERROR "Use an out-of-source build, for example cmake -B build")
endif()
find_package(Threads REQUIRED)

set(CSP_USE_RTABLE ON CACHE BOOL "Enable libcsp routing" FORCE)
set(CSP_BUILD_SAMPLES ON CACHE BOOL "Build libcsp ZMQ proxy" FORCE)
set(BUILD_SHARED_LIBS OFF CACHE BOOL "Build static libcsp" FORCE)

# Patch a disposable build-tree copy, never the pinned source submodule.
find_program(CSP_LAB_PATCH patch REQUIRED)
set(CSP_LAB_LIBCSP_SOURCE "${CMAKE_CURRENT_BINARY_DIR}/_deps/libcsp-src")
set_property(DIRECTORY APPEND PROPERTY CMAKE_CONFIGURE_DEPENDS
  "${CMAKE_CURRENT_SOURCE_DIR}/patches/libcsp/0001-zmq-frame-bounds.patch")
file(REMOVE_RECURSE "${CSP_LAB_LIBCSP_SOURCE}")
file(COPY "${CMAKE_CURRENT_SOURCE_DIR}/vendor/libcsp/"
     DESTINATION "${CSP_LAB_LIBCSP_SOURCE}" PATTERN ".git" EXCLUDE)
# REQUIRED keeps the pinned build strict. AUTO serves a caller's libcsp
# checkout, where the guard may already be upstream or no longer apply.
set(CSP_LAB_LIBCSP_PATCH "REQUIRED" CACHE STRING "Apply local libcsp patch: REQUIRED or AUTO")
set_property(CACHE CSP_LAB_LIBCSP_PATCH PROPERTY STRINGS REQUIRED AUTO)
set(CSP_LAB_LIBCSP_SOURCE_KIND "pinned" CACHE STRING "libcsp source recorded in the image")
set(CSP_LAB_LIBCSP_REV "" CACHE STRING "libcsp revision recorded in the image")
set(CSP_LAB_PATCH_FILE "${CMAKE_CURRENT_SOURCE_DIR}/patches/libcsp/0001-zmq-frame-bounds.patch")
if(CSP_LAB_LIBCSP_PATCH STREQUAL "REQUIRED")
  execute_process(
    COMMAND "${CSP_LAB_PATCH}" --batch -p1 -i "${CSP_LAB_PATCH_FILE}"
    WORKING_DIRECTORY "${CSP_LAB_LIBCSP_SOURCE}"
    COMMAND_ERROR_IS_FATAL ANY)
  set(CSP_LAB_PATCH_STATUS "applied")
elseif(CSP_LAB_LIBCSP_PATCH STREQUAL "AUTO")
  execute_process(
    COMMAND "${CSP_LAB_PATCH}" --batch --dry-run -p1 -i "${CSP_LAB_PATCH_FILE}"
    WORKING_DIRECTORY "${CSP_LAB_LIBCSP_SOURCE}"
    RESULT_VARIABLE CSP_LAB_PATCH_FORWARD OUTPUT_QUIET ERROR_QUIET)
  if(CSP_LAB_PATCH_FORWARD EQUAL 0)
    execute_process(
      COMMAND "${CSP_LAB_PATCH}" --batch -p1 -i "${CSP_LAB_PATCH_FILE}"
      WORKING_DIRECTORY "${CSP_LAB_LIBCSP_SOURCE}"
      COMMAND_ERROR_IS_FATAL ANY)
    set(CSP_LAB_PATCH_STATUS "applied")
  else()
    set(CSP_LAB_PATCH_STATUS "skipped")
    message(WARNING "csp-lab ZMQ frame patch does not apply; building this libcsp unpatched")
  endif()
else()
  message(FATAL_ERROR "CSP_LAB_LIBCSP_PATCH must be REQUIRED or AUTO")
endif()
file(STRINGS "${CSP_LAB_LIBCSP_SOURCE}/CMakeLists.txt" CSP_LAB_LIBCSP_PROJECT
     REGEX "^project\\(CSP VERSION [0-9.]+" LIMIT_COUNT 1)
string(REGEX MATCH "[0-9]+(\\.[0-9]+)*" CSP_LAB_LIBCSP_VERSION "${CSP_LAB_LIBCSP_PROJECT}")
if(NOT CSP_LAB_LIBCSP_VERSION)
  set(CSP_LAB_LIBCSP_VERSION "unknown")
endif()
if(CSP_LAB_LIBCSP_REV)
  set(CSP_LAB_LIBCSP_REV_JSON "\"${CSP_LAB_LIBCSP_REV}\"")
else()
  set(CSP_LAB_LIBCSP_REV_JSON "null")
endif()
file(WRITE "${CMAKE_CURRENT_BINARY_DIR}/libcsp-build.json"
  "{\"source\":\"${CSP_LAB_LIBCSP_SOURCE_KIND}\",\"version\":\"${CSP_LAB_LIBCSP_VERSION}\",\"revision\":${CSP_LAB_LIBCSP_REV_JSON},\"labPatch\":\"${CSP_LAB_PATCH_STATUS}\"}\n")
configure_file(native/zmq_frame.h
  "${CSP_LAB_LIBCSP_SOURCE}/include/csp/interfaces/csp_lab_zmq_frame.h" COPYONLY)
add_subdirectory("${CSP_LAB_LIBCSP_SOURCE}" vendor/libcsp)

add_executable(csp-lab-native native/main.c)
target_link_libraries(csp-lab-native PRIVATE csp csp_common Threads::Threads)

option(CSP_LAB_BUILD_TESTS "Build native frame bounds tests" OFF)
if(CSP_LAB_BUILD_TESTS)
  add_executable(csp-lab-frame-tests test/native-bounds/frame_copy.c)
  target_include_directories(csp-lab-frame-tests PRIVATE native)
  target_link_libraries(csp-lab-frame-tests PRIVATE csp csp_common Threads::Threads)
  add_executable(csp-lab-frame-injector test/native-bounds/inject.c)
  target_link_libraries(csp-lab-frame-injector PRIVATE csp csp_common Threads::Threads zmq)
  add_executable(csp-lab-service-guard test/native-bounds/service_guard.c)
  target_link_libraries(csp-lab-service-guard PRIVATE csp csp_common Threads::Threads)
endif()
