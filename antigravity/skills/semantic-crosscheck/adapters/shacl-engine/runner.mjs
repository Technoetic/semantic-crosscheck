// shacl-engine runner for semantic-crosscheck (v0.53.0).
//
// shacl-engine (https://github.com/rdf-ext/shacl-engine, MIT) is a JavaScript
// library without a CLI, so this thin runner is the executable the Python
// adapter (shacl_engine.py) speaks to:
//
//   node runner.mjs validate --shapes shapes.ttl --data data.ttl
//
// It parses both Turtle graphs with @rdfjs/parser-n3, validates with
// shacl-engine (including its SPARQL constraint/target support), and prints
// one JSON report to stdout:
//   {"conforms": bool, "results": [{"focusNode": iri, "sourceShape": iri,
//     "severity": iri, "component": iri, "path": iri|null,
//     "value": lexical|null, "valueDatatype": iri|null}]}
// Blank nodes are written "_:<id>". Any failure exits 2 with the message on
// stderr; nothing but the JSON report goes to stdout.

import { readFile } from 'node:fs/promises'
import { Readable } from 'node:stream'
import ParserN3 from '@rdfjs/parser-n3'
import dataModel from '@rdfjs/data-model'
import datasetFactory from '@rdfjs/dataset'
import Validator from 'shacl-engine/Validator.js'
import { validations, targetResolvers } from 'shacl-engine/sparql.js'

const factory = dataModel
factory.dataset = datasetFactory.dataset.bind(datasetFactory)

async function parseTurtle (path) {
  const text = await readFile(path, 'utf8')
  const parser = new ParserN3({ factory })
  const dataset = factory.dataset()
  for await (const quad of parser.import(Readable.from([text]))) {
    dataset.add(quad)
  }
  return dataset
}

function termText (term) {
  if (!term) return null
  if (term.termType === 'BlankNode') return '_:' + term.value
  return term.value
}

function firstTerm (ptr) {
  return ptr && ptr.terms && ptr.terms.length > 0 ? ptr.terms[0] : null
}

function pathIri (path) {
  if (!path || path.length !== 1) return null
  const step = path[0]
  if (step.quantifier !== 'one' || step.start !== 'subject' || step.predicates.length !== 1) return null
  return step.predicates[0].value
}

async function main (argv) {
  const [command, ...rest] = argv
  if (command !== 'validate') {
    throw new Error('usage: runner.mjs validate --shapes <shapes.ttl> --data <data.ttl>')
  }
  const options = {}
  for (let i = 0; i < rest.length; i += 2) {
    const flag = rest[i]
    if ((flag !== '--shapes' && flag !== '--data') || i + 1 >= rest.length) {
      throw new Error('usage: runner.mjs validate --shapes <shapes.ttl> --data <data.ttl>')
    }
    options[flag.slice(2)] = rest[i + 1]
  }
  if (!options.shapes || !options.data) {
    throw new Error('usage: runner.mjs validate --shapes <shapes.ttl> --data <data.ttl>')
  }
  const shapes = await parseTurtle(options.shapes)
  const data = await parseTurtle(options.data)
  const validator = new Validator(shapes, { factory, validations, targetResolvers })
  const report = await validator.validate({ dataset: data })
  const results = report.results.map(result => {
    const value = firstTerm(result.value)
    return {
      focusNode: termText(firstTerm(result.focusNode)),
      sourceShape: termText(firstTerm(result.shape.ptr)),
      severity: termText(result.severity),
      component: termText(result.constraintComponent),
      path: pathIri(result.path),
      value: value ? value.value : null,
      valueDatatype: value && value.datatype ? value.datatype.value : null
    }
  })
  process.stdout.write(JSON.stringify({ conforms: report.conforms, results }) + '\n')
}

main(process.argv.slice(2)).catch(error => {
  process.stderr.write('shacl-engine runner: ' + (error && error.message ? error.message : String(error)) + '\n')
  process.exit(2)
})
