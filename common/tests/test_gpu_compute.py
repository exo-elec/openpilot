"""GPU selection and memory policy tests without a target driver."""
import importlib.util
from pathlib import Path
from types import SimpleNamespace
import unittest
from unittest.mock import Mock

spec = importlib.util.spec_from_file_location('gpu_compute_under_test', Path(__file__).parents[1] / 'gpu_compute.py')
gpu = importlib.util.module_from_spec(spec)
spec.loader.exec_module(gpu)


class TestGPUCompute(unittest.TestCase):
  def runtime(self, devices):
    platform = SimpleNamespace(get_devices=Mock(return_value=devices))
    cl = SimpleNamespace(device_type=SimpleNamespace(GPU=4), Error=RuntimeError,
                         get_platforms=lambda: [platform], Context=Mock(return_value=object()),
                         CommandQueue=Mock(return_value=Mock()))
    return cl, platform

  def device(self, name='Mali-G610', kind=4):
    return SimpleNamespace(name=name, type=kind, global_mem_size=1024 ** 3, max_mem_alloc_size=64 * 1024 ** 2)

  def test_gpu_only_enumeration_and_queue(self):
    device = self.device()
    cl, platform = self.runtime([device])
    runtime = gpu.GPUCompute(cl_module=cl)
    platform.get_devices.assert_called_once_with(device_type=4)
    self.assertIs(runtime.device, device)
    cl.CommandQueue.assert_called_once_with(runtime.context, device=device, properties=0)

  def test_cpu_device_is_rejected_even_if_icd_returns_it(self):
    cl, _ = self.runtime([self.device('CPU', 2)])
    with self.assertRaises(gpu.GPUUnavailable):
      gpu.GPUCompute(cl_module=cl)
    cl.Context.assert_not_called()

  def test_device_failure_does_not_select_cpu(self):
    cl, _ = self.runtime([self.device()])
    cl.Context.side_effect = RuntimeError('driver error')
    with self.assertRaisesRegex(gpu.GPUUnavailable, 'driver error'):
      gpu.GPUCompute(cl_module=cl)

  def test_memory_budget_and_single_allocation(self):
    cl, _ = self.runtime([self.device()])
    runtime = gpu.GPUCompute(cl_module=cl)
    self.assertEqual(runtime.check_allocations([1024, 2048]), 3072)
    for sizes in ([129 * 1024 ** 2], [65 * 1024 ** 2], [50 * 1024 ** 2] * 3):
      with self.assertRaises(gpu.GPUUnavailable):
        runtime.check_allocations(sizes)
    for sizes in ([0], [-1], [1.5], [True], [False]):
      with self.assertRaises(ValueError):
        runtime.check_allocations(sizes)

  def test_build_caches_program_and_wraps_cl_error(self):
    cl, _ = self.runtime([self.device()])
    built = object()
    prog = SimpleNamespace(build=Mock(return_value=built))
    cl.Program = Mock(return_value=prog)
    runtime = gpu.GPUCompute(cl_module=cl)
    self.assertIs(runtime.build('__kernel void k(){}'), built)
    self.assertIs(runtime.build('__kernel void k(){}'), built)
    cl.Program.assert_called_once()
    prog.build.assert_called_once_with(options=['-cl-std=CL1.2'])

    cl.Program.side_effect = cl.Error('compile error')
    with self.assertRaisesRegex(gpu.GPUUnavailable, 'compile error'):
      runtime.build('__kernel void bad(){}')

    runtime.close()
    with self.assertRaises(gpu.GPUUnavailable):
      runtime.build('__kernel void closed(){}')

  def test_smoke_test_success_mismatch_and_buffer_release(self):
    import numpy as np

    cl, _ = self.runtime([self.device()])
    cl.mem_flags = SimpleNamespace(WRITE_ONLY=1)
    cl.Program = Mock(return_value=SimpleNamespace(build=Mock(return_value=object())))
    buf = SimpleNamespace(release=Mock())
    cl.Buffer = Mock(return_value=buf)
    cl.Kernel = Mock(return_value=Mock())

    def fill_ok(queue, dst, src, is_blocking=True):
      dst[:] = np.array([1, 2, 5, 10], dtype=np.float32)

    cl.enqueue_copy = Mock(side_effect=fill_ok)
    runtime = gpu.GPUCompute(cl_module=cl)
    runtime.smoke_test()
    buf.release.assert_called_once()

    buf.release.reset_mock()
    def fill_bad(queue, dst, src, is_blocking=True):
      dst[:] = np.zeros(4, dtype=np.float32)
    cl.enqueue_copy.side_effect = fill_bad
    with self.assertRaisesRegex(gpu.GPUUnavailable, 'mismatch'):
      runtime.smoke_test()
    buf.release.assert_called_once()

    buf.release.reset_mock()
    cl.Buffer.side_effect = cl.Error('alloc failed')
    with self.assertRaisesRegex(gpu.GPUUnavailable, 'alloc failed'):
      runtime.smoke_test()
    buf.release.assert_not_called()

  def test_close_is_idempotent_and_swallows_cl_error(self):
    cl, _ = self.runtime([self.device()])
    runtime = gpu.GPUCompute(cl_module=cl)
    queue = runtime.queue
    queue.finish.side_effect = cl.Error('lost device')
    runtime.close()
    runtime.close()
    queue.finish.assert_called_once()
    self.assertIsNone(runtime.queue)
    self.assertIsNone(runtime.context)
    self.assertIsNone(runtime.device)
    with self.assertRaises(gpu.GPUUnavailable):
      runtime.check_allocations([16])


if __name__ == '__main__':
  unittest.main()
