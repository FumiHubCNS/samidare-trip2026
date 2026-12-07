"""Check CAT-M GET maps without h445lib or TOML configuration.

Map paths are explicit arguments. Drawing returns a Plotly Figure with the original checker layout. Geometry comes from unchanged catm_lib classes.
"""
import argparse
import pathlib
import random
from collections import defaultdict
from itertools import product


def generate_random_html_color():
    return '#{:06x}'.format(random.randint(0, 0xFFFFFF))


def check_and_return_list(raw, debugFlag=False):
    values = list(raw) if isinstance(raw, (list, tuple)) else [raw]
    if debugFlag:
        print(values)
    return values


def get_index_from_value(data, value):
    try:
        return data.index(value)
    except ValueError:
        return None


def classify_indices(values):
    result = defaultdict(list)
    for index, value in enumerate(values):
        result[value].append(index)
    return dict(result)


def get_list_attribute(obj, base_name):
    name = {'channel': 'channels', 'chan': 'channels'}.get(
        base_name.lower(), base_name.lower() + 's')
    value = getattr(obj, name)
    if not isinstance(value, list):
        raise TypeError(f'Attribute {name!r} must be a list')
    return value


def read_get_map(map_path):
    """Read seven integer columns, ignoring everything after #."""
    records = []
    path = pathlib.Path(map_path).expanduser()
    for line_number, line in enumerate(path.read_text().splitlines(), 1):
        fields = line.split('#', 1)[0].split()
        if not fields:
            continue
        if len(fields) != 7:
            raise ValueError(f'{path}:{line_number}: expected 7 columns')
        try:
            records.append(tuple(map(int, fields)))
        except ValueError as error:
            raise ValueError(f'{path}:{line_number}: expected integers') from error
    return records


def attach_get_map(pad_array, map_path):
    """Attach GET addresses by pad ID, regardless of geometry storage order."""
    indices = {pad_id: i for i, pad_id in enumerate(pad_array.ids)}
    if len(indices) != len(pad_array.ids):
        raise ValueError('Duplicate geometry pad IDs')
    addresses = {}
    seen_ids = set()
    seen_addresses = set()
    for category, pad_id, max_channel, cobo, asad, aget, channel in read_get_map(map_path):
        if pad_id not in indices:
            raise ValueError(f'{map_path}: unknown pad ID {pad_id}')
        if pad_id in seen_ids:
            raise ValueError(f'{map_path}: duplicate pad ID {pad_id}')
        address = cobo, asad, aget, channel
        if min(address) < 0:
            raise ValueError(f'{map_path}: negative GET address {address}')
        if address in seen_addresses:
            raise ValueError(f'{map_path}: duplicate GET address {address}')
        seen_ids.add(pad_id)
        seen_addresses.add(address)
        addresses[pad_id] = address
    # None means unmapped; do not pretend an unassigned pad is channel zero.
    for column, name in enumerate(('cobos', 'asads', 'agets', 'channels')):
        setattr(pad_array, name, [addresses[p][column] if p in addresses else None
                                  for p in pad_array.ids])
    return pad_array


def get_padarrays_with_map(beam_tpc_map_path=None, recoil_tpc_map_path=None,
                           ssd_map_path=None):
    """Return [beam, recoil, SSD]; omitted paths leave that detector unmapped."""
    from catm_lib.readoutpad import catm
    paths = beam_tpc_map_path, recoil_tpc_map_path, ssd_map_path
    if all(path is None for path in paths):
        raise ValueError('Provide at least one map path')
    pads = [catm.get_beam_tpc_array(), catm.get_recoil_tpc_array(), catm.get_ssd_array()]
    for pad, path in zip(pads, paths):
        if path is None:
            for name in ('cobos', 'asads', 'agets', 'channels'):
                setattr(pad, name, [None] * len(pad.ids))
        else:
            attach_get_map(pad, path)
    return pads


def match_filter(values, ref_val):
    return [v is not None and (ref_val < 0 or v == ref_val) for v in values]


def get_map_sort_result_list(pad_list=None, ref_cobo=-1, ref_asad=-1,
                             ref_aget=-1, ref_chan=-1):
    if pad_list is None:
        return None
    result = []
    for pad in pad_list:
        masks = [match_filter(values, ref) for values, ref in zip(
            (pad.cobos, pad.asads, pad.agets, pad.channels),
            (ref_cobo, ref_asad, ref_aget, ref_chan))]
        result.append([int(all(flags)) for flags in zip(*masks)])
    return result


def get_matching_indices(data, cobo_value=-1, asad_value=-1,
                          aget_value=-1, channel_value=-1):
    mask = get_map_sort_result_list([data], cobo_value, asad_value,
                                    aget_value, channel_value)[0]
    return [i for i, match in enumerate(mask) if match]


def _validate_pads(padsinfo):
    if padsinfo is None or len(padsinfo) != 3:
        raise ValueError('padsinfo must be [beam_tpc, recoil_tpc, ssd]')


def _plotly_colors(name, count):
    from plotly.colors import sample_colorscale
    aliases = {'rainbow': 'Rainbow', 'viridis': 'Viridis',
               'turbo': 'Turbo', 'plasma': 'Plasma', 'jet': 'Jet'}
    return sample_colorscale(aliases.get(name.lower(), name),
                             [i / max(1, count - 1) for i in range(count)])


def _render(padsinfo, selections, labels, colors, showflag, savepath, legendflag,
            *, theme='light', title=None, width=1200, height=900):
    """Return Plotly Figure: recoil center, beam below, unfolded SSD sides.

    SSD strips use the original checker's schematic +/-8 mm offsets, not
    a literal xz projection (the SSD faces lie in yz).
    """
    import plotly.graph_objects as go
    from plotly.subplots import make_subplots
    if theme not in ('light', 'dark'):
        raise ValueError("theme must be 'light' or 'dark'")
    dark = theme == 'dark'
    foreground = '#e5e7eb' if dark else '#222222'
    default = '#4b5563' if dark else '#d3d3d3'
    edge = '#9ca3af' if dark else '#a9a9a9'
    fig = make_subplots(
        rows=2, cols=3,
        specs=[[{}, {}, {}], [None, {}, None]],
        column_widths=[0.12, 0.76, 0.12], row_heights=[0.92, 0.08],
        horizontal_spacing=0.035, vertical_spacing=0.07,
        subplot_titles=['', '', '', ''],
    )
    visible_categories = set()
    for detector, pad in enumerate(padsinfo):
        assignment = [None] * len(pad.ids)
        for category, indices in enumerate(selections[detector]):
            for index in indices:
                assignment[index] = category
        for i, vertices in enumerate(pad.pads):
            if detector == 0:
                row, col = 2, 2
                xs, ys = [v[0] for v in vertices], [v[2] for v in vertices]
            elif detector == 1:
                row, col = 1, 2
                xs, ys = [v[0] for v in vertices], [v[2] for v in vertices]
            else:
                row, col = 1, 1 if pad.ids[i] < 48 else 3
                center = -255 if col == 1 else 255
                offset = -8 if pad.ids[i] < 24 or 48 <= pad.ids[i] < 72 else 8
                zmin, zmax = min(v[2] for v in vertices), max(v[2] for v in vertices)
                xs = [center, center + offset, center + offset, center]
                ys = [zmin, zmin, zmax, zmax]
            category = assignment[i]
            label = 'unselected' if category is None else labels[category]
            if category is not None:
                visible_categories.add(category)
            hover = f'pad={pad.ids[i]}<br>{label}'
            for attr, name in [('cobos', 'CoBo'), ('asads', 'AsAd'),
                               ('agets', 'AGET'), ('channels', 'channel')]:
                hover += f'<br>{name}={getattr(pad, attr)[i]}'
            fig.add_trace(go.Scatter(
                x=xs + xs[:1], y=ys + ys[:1], mode='lines',
                fill='toself', fillcolor=default if category is None else colors[category],
                line=dict(color=edge, width=0.5),
                showlegend=False, hoveron='fills', hoverinfo='text', hovertext=hover,
                name=str(pad.ids[i]),
            ), row=row, col=col)
    if legendflag:
        for category in sorted(visible_categories):
            fig.add_trace(go.Scatter(
                x=[None], y=[None], mode='markers', name=labels[category],
                marker=dict(color=colors[category], symbol='square', size=10),
                hoverinfo='skip', showlegend=True,
            ), row=1, col=2)
    for row, col, xrange, yrange in [
        (1, 1, [-270, -240], [-170, 230]),
        (1, 2, [-160, 160], [-170, 230]),
        (1, 3, [240, 270], [-170, 230]),
        (2, 2, [-160, 160], [-270, -240]),
    ]:
        panel = fig.get_subplot(row, col)
        xref = panel.xaxis.plotly_name.replace('axis', '')
        fig.update_xaxes(title_text='x [mm]', range=xrange,
                          showgrid=False, zeroline=False, row=row, col=col)
        fig.update_yaxes(title_text='z [mm]', range=yrange,
                          scaleanchor=xref, scaleratio=1,
                          showgrid=False, zeroline=False, row=row, col=col)
    fig.update_layout(
        template='plotly_dark' if dark else 'plotly_white',
        paper_bgcolor='rgba(0,0,0,0)', plot_bgcolor='rgba(0,0,0,0)',
        font=dict(color=foreground), width=width, height=height,
        title=dict(text=title), showlegend=legendflag,
    )
    if savepath is not None:
        path = pathlib.Path(savepath).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        if path.suffix.lower() in ('.html', '.htm'):
            fig.write_html(str(path))
        elif path.suffix.lower() == '.json':
            fig.write_json(str(path))
        else:
            fig.write_image(str(path))  # Requires Kaleido for static images.
    if showflag:
        fig.show()
    return fig


def check_all_map(padsinfo=None, refname='cobo', showflag=False,
                   savepath=None, legendflag=False, *, theme='light',
                   title=None, width=1200, height=900):
    """Return a Plotly Figure colored by CoBo/AsAd/AGET/channel."""
    _validate_pads(padsinfo)
    data = [get_list_attribute(pad, refname) for pad in padsinfo]
    categories = sorted({v for values in data for v in values if v is not None})
    if not categories:
        raise ValueError(f'No mapped values for {refname!r}')
    palette = ['#B844A0', '#5F75D7', '#44B86B', '#CCDF41', '#66E5E3']
    colors = palette[:len(categories)] if len(categories) <= len(palette) else _plotly_colors('Turbo', len(categories))
    selections = [[[i for i, v in enumerate(values) if v == category]
                   for category in categories] for values in data]
    return _render(padsinfo, selections, [str(v) for v in categories], colors,
                   showflag, savepath, legendflag, theme=theme, title=title,
                   width=width, height=height)


def check_position_with_cobo_adad_aget(
    padsinfo=None, cobo=-1, asad=-1, aget=-1, chan=-1,
    showflag=False, savepath=None, legendflag=False, colormapname='rainbow',
    *, theme='light', title=None, width=1200, height=900,
):
    """Return Plotly Figure; scalar/list addresses and -1 wildcards supported."""
    _validate_pads(padsinfo)
    combinations = list(product(*(check_and_return_list(v) for v in (cobo, asad, aget, chan))))
    if not combinations:
        raise ValueError('Filter lists cannot be empty')
    selections = [[] for _ in padsinfo]
    for combination in combinations:
        masks = get_map_sort_result_list(padsinfo, *combination)
        for selected, mask in zip(selections, masks):
            selected.append([i for i, match in enumerate(mask) if match])
    colors = _plotly_colors(colormapname, len(combinations))
    return _render(padsinfo, selections, [str(c) for c in combinations], colors,
                   showflag, savepath, legendflag, theme=theme, title=title,
                   width=width, height=height)


# Correct spelling, while retaining compatibility with the original API.
check_position_with_cobo_asad_aget = check_position_with_cobo_adad_aget


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--beam-tpc-map', type=pathlib.Path)
    parser.add_argument('--recoil-tpc-map', type=pathlib.Path)
    parser.add_argument('--ssd-map', type=pathlib.Path)
    parser.add_argument('-t', '--type', type=int, choices=(0, 1), default=0)
    parser.add_argument('-l', '--label', choices=('cobo', 'asad', 'aget', 'channel'), default='cobo')
    parser.add_argument('-cm', '--colormap-name', default='rainbow')
    parser.add_argument('--cobo', nargs='+', type=int, default=[-1])
    parser.add_argument('--asad', nargs='+', type=int, default=[-1])
    parser.add_argument('--aget', nargs='+', type=int, default=[-1])
    parser.add_argument('--channel', nargs='+', type=int, default=[-1])
    parser.add_argument('-pf', '--plot-flag', action='store_true')
    parser.add_argument('-lf', '--legend-flag', action='store_true')
    parser.add_argument('--savepath', type=pathlib.Path)
    parser.add_argument('--theme', choices=('light', 'dark'), default='light')
    args = parser.parse_args()
    if not any((args.beam_tpc_map, args.recoil_tpc_map, args.ssd_map)):
        parser.error('Provide at least one --beam-tpc-map, --recoil-tpc-map or --ssd-map')
    pads = get_padarrays_with_map(args.beam_tpc_map, args.recoil_tpc_map, args.ssd_map)
    options = dict(showflag=args.plot_flag, savepath=args.savepath, legendflag=args.legend_flag, theme=args.theme)
    if args.type == 0:
        check_all_map(pads, refname=args.label, **options)
    else:
        check_position_with_cobo_asad_aget(pads, cobo=args.cobo, asad=args.asad,
            aget=args.aget, chan=args.channel, colormapname=args.colormap_name, **options)


# Additional explicit-path utilities retained from h445_utilities.
import pickle
import xml.etree.ElementTree as ET

def get_xcfg_tree(input_path=None):
    if input_path is None:
        print('input path is none')
        return
    tree = ET.parse(input_path)
    root = tree.getroot()
    return root

def get_xcfg_node(input_path=None, node_id_name='CoBo'):
    if input_path is None:
        print('input path is none')
        return
    root = get_xcfg_tree(input_path)
    cobo_node = root.find(f".//Node[@id='{node_id_name}']")
    return cobo_node

def get_xcfg_instance(node=None, instance_id_name='*'):
    if node is None:
        print('input path is none')
        return
    instance = node.find(f".//Instance[@id='{instance_id_name}']")
    return instance

def get_xcfg_block(instance=None, label_name='AsAd', block_name='0'):
    if instance is None:
        print('input path is none')
        return
    block_data = instance.find(f".//{label_name}[@id='{block_name}']")
    return block_data

def print_xcfg_tree(element=None, indent=0, indent_label=1):
    if element is None:
        print('input path is none')
        return
    if indent == indent_label:
        print('  ' * indent + f'{element.tag}: {element.attrib}')
    for child in element:
        print_xcfg_tree(child, indent + 1, indent_label)

def write_text(input_path=None, output_path=None):
    import pandas as pd
    if input_path is None:
        print('input path is none')
        return
    if output_path is None:
        print('input path is none')
        return
    cobo_node = get_xcfg_node(input_path)
    cobos_list = ['*', '0', '1', '2', '3']
    asads_list = ['*', '0', '1', '2', '3']
    agets_list = ['*', '0', '1', '2', '3']
    threshold_map = []
    for i in range(len(cobos_list)):
        instance = get_xcfg_instance(cobo_node, cobos_list[i])
        if instance is not None:
            cobo_id_block = instance.find(f'./Module/coboId')
            cobo_id = cobo_id_block.text if cobo_id_block is not None else -1
            for j in range(len(asads_list)):
                asad = get_xcfg_block(instance, 'AsAd', asads_list[j])
                if asad is not None:
                    for k in range(len(agets_list)):
                        aget = get_xcfg_block(asad, 'Aget', agets_list[k])
                        if aget is not None:
                            global_threshold_block = aget.find(f'./Global/Reg1/GlobalThresholdValue')
                            global_threshold = global_threshold_block.text if global_threshold_block is not None else -1
                            channels = aget.findall('channel')
                            for l in range(len(channels)):
                                lsb_threshold_block = channels[l].find(f'./LSBThresholdValue')
                                lsb_threshold = lsb_threshold_block.text if lsb_threshold_block is not None else -1
                                threshold_map.append([cobos_list[i], asads_list[j], agets_list[k], channels[l].attrib.get('id'), cobo_id, global_threshold, lsb_threshold])
    pd_label_name = ['cobo', 'asad', 'aget', 'channel', 'coboId', 'global_threshold', 'LSB_threshold']
    data = pd.DataFrame(threshold_map, columns=pd_label_name)
    data.to_csv(output_path, index=False, sep='\t')
    print(f'save csv to {output_path}')

def read_text(input_path=None):
    import pandas as pd
    if input_path is not None:
        data = pd.read_csv(input_path, sep='\t')
        return data
    else:
        print('input path is none')

def save_class_object(data=None, output=None):
    if data is None or output is None:
        print(f'input object or output path is none')
    else:
        with open(output, 'wb') as f:
            pickle.dump(data, f)

def load_class_object(input=None):
    if input is None:
        print(f'input object or output path is none')
    else:
        with open(input, 'rb') as f:
            data = pickle.load(f)
        return data


if __name__ == '__main__':
    main()

