const ECC_PER_BLOCK = [0, 10, 16, 26, 18, 24, 16, 18, 22, 22]
const BLOCKS = [0, 1, 1, 1, 2, 2, 4, 4, 4, 5]
const MAX_VERSION = 9
const MASKS = 8
const LEVEL_M = 0
const PAD_BYTES = [0xec, 0x11]

type Grid = boolean[][]

export function qrMatrix(text: string, forcedMask?: number): Grid {
  const bytes = [...new TextEncoder().encode(text)]
  const version = smallestVersion(bytes.length)
  const size = version * 4 + 17
  const modules = square(size)
  const reserved = square(size)
  const set = (x: number, y: number, dark: boolean) => {
    modules[y][x] = dark
    reserved[y][x] = true
  }

  drawFunctionPatterns(version, size, set)
  drawCodewords(withErrorCorrection(dataCodewords(bytes, version), version), modules, reserved)
  const mask = forcedMask ?? bestMask(modules, reserved, set, size)
  applyMask(mask, modules, reserved)
  drawFormatBits(mask, size, set)

  return modules
}

function smallestVersion(length: number): number {
  for (let version = 1; version <= MAX_VERSION; version++) {
    if (4 + 8 + length * 8 <= dataCapacity(version) * 8) {
      return version
    }
  }
  throw new Error(`QR text of ${length} bytes is longer than version ${MAX_VERSION} holds`)
}

function rawModules(version: number): number {
  let result = (16 * version + 128) * version + 64
  if (version >= 2) {
    const aligns = Math.floor(version / 7) + 2
    result -= (25 * aligns - 10) * aligns - 55
    if (version >= 7) {
      result -= 36
    }
  }
  return result
}

function dataCapacity(version: number): number {
  return Math.floor(rawModules(version) / 8) - ECC_PER_BLOCK[version] * BLOCKS[version]
}

function square(size: number): Grid {
  return Array.from({ length: size }, () => Array<boolean>(size).fill(false))
}

function dataCodewords(bytes: number[], version: number): number[] {
  const capacity = dataCapacity(version) * 8
  const bits: number[] = []
  const push = (value: number, length: number) => {
    for (let i = length - 1; i >= 0; i--) {
      bits.push((value >>> i) & 1)
    }
  }

  push(0b0100, 4)
  push(bytes.length, 8)
  bytes.forEach((byte) => push(byte, 8))
  push(0, Math.min(4, capacity - bits.length))
  push(0, (8 - (bits.length % 8)) % 8)
  for (let i = 0; bits.length < capacity; i++) {
    push(PAD_BYTES[i % 2], 8)
  }

  const words: number[] = []
  for (let i = 0; i < bits.length; i += 8) {
    words.push(bits.slice(i, i + 8).reduce((word, bit) => (word << 1) | bit, 0))
  }
  return words
}

function withErrorCorrection(data: number[], version: number): number[] {
  const blockCount = BLOCKS[version]
  const eccLength = ECC_PER_BLOCK[version]
  const raw = Math.floor(rawModules(version) / 8)
  const shortBlocks = blockCount - (raw % blockCount)
  const shortLength = Math.floor(raw / blockCount)
  const divisor = rsDivisor(eccLength)
  const blocks: number[][] = []

  for (let i = 0, offset = 0; i < blockCount; i++) {
    const block = data.slice(offset, offset + shortLength - eccLength + (i < shortBlocks ? 0 : 1))
    offset += block.length
    const ecc = rsRemainder(block, divisor)
    if (i < shortBlocks) {
      block.push(0)
    }
    blocks.push([...block, ...ecc])
  }

  const result: number[] = []
  for (let i = 0; i < blocks[0].length; i++) {
    blocks.forEach((block, j) => {
      if (i !== shortLength - eccLength || j >= shortBlocks) {
        result.push(block[i])
      }
    })
  }
  return result
}

function rsDivisor(degree: number): number[] {
  const result = Array<number>(degree).fill(0)
  result[degree - 1] = 1
  let root = 1

  for (let i = 0; i < degree; i++) {
    for (let j = 0; j < degree; j++) {
      result[j] = gfMultiply(result[j], root)
      if (j + 1 < degree) {
        result[j] ^= result[j + 1]
      }
    }
    root = gfMultiply(root, 2)
  }
  return result
}

function rsRemainder(data: number[], divisor: number[]): number[] {
  const result = divisor.map(() => 0)

  for (const byte of data) {
    const factor = byte ^ (result.shift() as number)
    result.push(0)
    divisor.forEach((coefficient, i) => {
      result[i] ^= gfMultiply(coefficient, factor)
    })
  }
  return result
}

function gfMultiply(x: number, y: number): number {
  let z = 0
  for (let i = 7; i >= 0; i--) {
    z = (z << 1) ^ ((z >>> 7) * 0x11d)
    z ^= ((y >>> i) & 1) * x
  }
  return z
}

function drawFunctionPatterns(version: number, size: number, set: (x: number, y: number, dark: boolean) => void) {
  for (let i = 0; i < size; i++) {
    set(6, i, i % 2 === 0)
    set(i, 6, i % 2 === 0)
  }

  for (const [x, y] of [[3, 3], [size - 4, 3], [3, size - 4]]) {
    drawSquare(x, y, 4, size, (distance) => distance !== 2 && distance !== 4, set)
  }

  const aligns = alignmentPositions(version, size)
  const last = aligns.length - 1
  aligns.forEach((x, i) => {
    aligns.forEach((y, j) => {
      const nearFinder = (i === 0 && j === 0) || (i === 0 && j === last) || (i === last && j === 0)
      if (!nearFinder) {
        drawSquare(x, y, 2, size, (distance) => distance !== 1, set)
      }
    })
  })

  drawFormatBits(0, size, set)
  drawVersion(version, size, set)
}

function drawSquare(cx: number, cy: number, radius: number, size: number, dark: (distance: number) => boolean, set: (x: number, y: number, dark: boolean) => void) {
  for (let dy = -radius; dy <= radius; dy++) {
    for (let dx = -radius; dx <= radius; dx++) {
      const x = cx + dx
      const y = cy + dy
      if (x >= 0 && x < size && y >= 0 && y < size) {
        set(x, y, dark(Math.max(Math.abs(dx), Math.abs(dy))))
      }
    }
  }
}

function alignmentPositions(version: number, size: number): number[] {
  if (version === 1) {
    return []
  }
  const count = Math.floor(version / 7) + 2
  const step = Math.ceil((version * 4 + 4) / (count * 2 - 2)) * 2

  const result = [6]
  for (let position = size - 7; result.length < count; position -= step) {
    result.splice(1, 0, position)
  }
  return result
}

function drawFormatBits(mask: number, size: number, set: (x: number, y: number, dark: boolean) => void) {
  const data = (LEVEL_M << 3) | mask
  let remainder = data
  for (let i = 0; i < 10; i++) {
    remainder = (remainder << 1) ^ ((remainder >>> 9) * 0x537)
  }
  const bits = ((data << 10) | remainder) ^ 0x5412
  const bit = (i: number) => ((bits >>> i) & 1) === 1

  for (let i = 0; i <= 5; i++) {
    set(8, i, bit(i))
  }
  set(8, 7, bit(6))
  set(8, 8, bit(7))
  set(7, 8, bit(8))
  for (let i = 9; i < 15; i++) {
    set(14 - i, 8, bit(i))
  }
  for (let i = 0; i < 8; i++) {
    set(size - 1 - i, 8, bit(i))
  }
  for (let i = 8; i < 15; i++) {
    set(8, size - 15 + i, bit(i))
  }
  set(8, size - 8, true)
}

function drawVersion(version: number, size: number, set: (x: number, y: number, dark: boolean) => void) {
  if (version < 7) {
    return
  }
  let remainder = version
  for (let i = 0; i < 12; i++) {
    remainder = (remainder << 1) ^ ((remainder >>> 11) * 0x1f25)
  }
  const bits = (version << 12) | remainder

  for (let i = 0; i < 18; i++) {
    const dark = ((bits >>> i) & 1) === 1
    const a = size - 11 + (i % 3)
    const b = Math.floor(i / 3)
    set(a, b, dark)
    set(b, a, dark)
  }
}

function drawCodewords(data: number[], modules: Grid, reserved: Grid) {
  const size = modules.length
  let index = 0

  for (let right = size - 1; right >= 1; right -= 2) {
    if (right === 6) {
      right = 5
    }
    const upward = ((right + 1) & 2) === 0
    for (let vertical = 0; vertical < size; vertical++) {
      const y = upward ? size - 1 - vertical : vertical
      for (const x of [right, right - 1]) {
        if (reserved[y][x] || index >= data.length * 8) {
          continue
        }
        modules[y][x] = ((data[index >>> 3] >>> (7 - (index & 7))) & 1) === 1
        index++
      }
    }
  }
}

function maskHit(mask: number, x: number, y: number): boolean {
  switch (mask) {
    case 0:
      return (x + y) % 2 === 0
    case 1:
      return y % 2 === 0
    case 2:
      return x % 3 === 0
    case 3:
      return (x + y) % 3 === 0
    case 4:
      return (Math.floor(x / 3) + Math.floor(y / 2)) % 2 === 0
    case 5:
      return ((x * y) % 2) + ((x * y) % 3) === 0
    case 6:
      return (((x * y) % 2) + ((x * y) % 3)) % 2 === 0
    default:
      return (((x + y) % 2) + ((x * y) % 3)) % 2 === 0
  }
}

function applyMask(mask: number, modules: Grid, reserved: Grid) {
  modules.forEach((row, y) => {
    row.forEach((dark, x) => {
      if (!reserved[y][x] && maskHit(mask, x, y)) {
        row[x] = !dark
      }
    })
  })
}

function bestMask(modules: Grid, reserved: Grid, set: (x: number, y: number, dark: boolean) => void, size: number): number {
  let best = 0
  let lowest = Infinity

  for (let mask = 0; mask < MASKS; mask++) {
    applyMask(mask, modules, reserved)
    drawFormatBits(mask, size, set)
    const score = penalty(modules)
    if (score < lowest) {
      best = mask
      lowest = score
    }
    applyMask(mask, modules, reserved)
  }
  return best
}

function penalty(modules: Grid): number {
  const size = modules.length
  const columns = modules.map((_, x) => modules.map((row) => row[x]))
  let score = 0

  for (const line of [...modules, ...columns]) {
    score += runPenalty(line)
  }
  for (let y = 0; y + 1 < size; y++) {
    for (let x = 0; x + 1 < size; x++) {
      const dark = modules[y][x]
      if (modules[y][x + 1] === dark && modules[y + 1][x] === dark && modules[y + 1][x + 1] === dark) {
        score += 3
      }
    }
  }
  const darkCount = modules.flat().filter(Boolean).length
  score += Math.floor(Math.abs(darkCount * 20 - size * size * 10) / (size * size)) * 10

  return score
}

function runPenalty(line: boolean[]): number {
  let score = 0
  let run = 1

  for (let i = 1; i <= line.length; i++) {
    if (i < line.length && line[i] === line[i - 1]) {
      run++
      continue
    }
    if (run >= 5) {
      score += run - 2
    }
    run = 1
  }
  return score
}
