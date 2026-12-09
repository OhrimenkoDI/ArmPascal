"""Check a normal GOZ-Window W7 UDP application echo on the isolated Nucleo bench."""
import argparse
import ipaddress
import json
from pathlib import Path
import socket


ENDPOINT = ('10.17.3.15',4010)


def exchange(source):
    rows = []
    with socket.socket(socket.AF_INET,socket.SOCK_DGRAM) as client:
        client.bind((source,0))
        client.settimeout(1)
        for counter in range(1,4):
            request_id = b'ARM' + bytes([counter])
            client.sendto(request_id + bytes((0,0,0,0,255)), ENDPOINT)
            try:
                reply, peer = client.recvfrom(1024)
            except TimeoutError:
                rows.append({'id':request_id.hex(), 'timeout':True, 'matched':False})
            else:
                rows.append({'id':request_id.hex(), 'peer':peer, 'responseBytes':len(reply),
                             'matched':peer==ENDPOINT and len(reply)==10 and reply[:4]==request_id})
    return rows


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--source',type=ipaddress.IPv4Address,required=True)
    parser.add_argument('--output',type=Path,required=True)
    args = parser.parse_args()
    if args.source not in ipaddress.IPv4Network('10.17.3.0/24') or str(args.source)==ENDPOINT[0]:
        parser.error('Expected the host address on the isolated W7 bench')
    rows = exchange(str(args.source))
    report = {'source':str(args.source),'target':ENDPOINT,'requests':rows,
              'status':'passed' if all(row['matched'] for row in rows) else 'failed'}
    args.output.parent.mkdir(exist_ok=True,parents=True)
    args.output.write_text(json.dumps(report,indent=2)+'\n',encoding='utf-8')
    print(json.dumps(report,indent=2))
    raise SystemExit(0 if report['status']=='passed' else 1)


if __name__=='__main__':
    main()
